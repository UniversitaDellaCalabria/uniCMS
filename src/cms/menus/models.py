import sys

from copy import deepcopy

from django.db.models import Prefetch
from django.utils.translation import gettext_lazy as _

from cms.api.utils import check_user_permission_on_object
from cms.contexts.models import WebPath, models, settings
from cms.contexts.models_abstract import AbstractLockable
from cms.templates.models import (_lang_choices,
                                  ActivableModel,
                                  CreatedModifiedBy,
                                  SortableModel,
                                  TimeStampedModel)


class AbstractImportableMenu(object):

    def import_childs(self, child_list) -> bool:
        """
        create menu items importing a dictionary
        """
        items = deepcopy(child_list)
        for item in items:
            if not item: continue

            for i in 'link', 'parent_id', 'parent_name', 'menu_id', 'level':
                item.pop(i, None)
            item['menu'] = self.get_menu()
            childs = item.pop('childs', None)

            if item.get('webpath_id', None):
                item['webpath'] = WebPath.objects.get(pk=item['webpath_id'])

            obj = NavigationBarItem.objects.create(**item)
            if isinstance(self, NavigationBarItem):
                obj.parent = self
                obj.save()
            if childs:
                obj.import_childs(childs)
        return True


class NavigationBar(TimeStampedModel, ActivableModel, CreatedModifiedBy,
                    AbstractImportableMenu, AbstractLockable):
    name = models.CharField(max_length=255)

    class Meta:
        verbose_name_plural = _("Context Navigation Menus")

    def get_items(self, lang=settings.LANGUAGE, **kwargs):
        """
        returns the localized active items matching kwargs.
        The whole active tree is preloaded on each item,
        so that get_childs() on them (and on their childs)
        doesn't hit the database
        """
        tree = NavigationBarItem.load_localized_tree(menu_id=self.pk,
                                                     lang=lang)
        by_pk = {item.pk: item
                 for childs in tree.values()
                 for item in childs}
        pks = NavigationBarItem.objects.filter(menu=self,
                                               is_active=True,
                                               **kwargs)\
                                       .order_by('order')\
                                       .values_list('pk', flat=True)
        return [by_pk[pk] for pk in pks if pk in by_pk]

    def serialize(self, lang=settings.LANGUAGE, only_active=True):
        tree = NavigationBarItem.load_tree(menu_id=self.pk,
                                           lang=lang,
                                           only_active=only_active)
        data = []
        for root in tree.get(None, []):
            root._apply_localization(root._i18n[0] if root._i18n else None,
                                     lang)
            data.append(root.serialize(deep=True, lang=lang,
                                       only_active=only_active, tree=tree))
        return dict(name=self.name, is_active=self.is_active, childs=data)

    def get_menu(self):
        return self

    def __str__(self):
        return '{}'.format(self.name)


class NavigationBarItem(TimeStampedModel, SortableModel, ActivableModel,
                        CreatedModifiedBy, AbstractImportableMenu):
    """
    elements that builds up the navigation menu
    """
    menu = models.ForeignKey(NavigationBar,
                             on_delete=models.CASCADE,
                             related_name="related_menu")
    name = models.CharField(max_length=100)
    parent = models.ForeignKey('NavigationBarItem',
                               null=True, blank=True,
                               on_delete=models.CASCADE,
                               related_name="related_parent")
    webpath = models.ForeignKey(WebPath,
                                null=True, blank=True,
                                on_delete=models.SET_NULL,
                                related_name="linked_page")
    url = models.CharField(help_text=_("url"),
                           default='', blank=True, max_length=2048)
    publication = models.ForeignKey('cmspublications.Publication',
                                    null=True, blank=True,
                                    related_name='pub',
                                    on_delete=models.SET_NULL)
    inherited_content = models.ForeignKey('cmspublications.Publication',
                                          null=True, blank=True,
                                          related_name='inherited_content',
                                          on_delete=models.SET_NULL,
                                          help_text=_("Takes additional "
                                                      "contents from a "
                                                      "publication"))

    class Meta:
        verbose_name_plural = _("Context Navigation Menu Items")
        ordering = ('order',)

    def save(self, *args, **kwargs):
        if self.parent == self or self.item_in_childs(self.parent):
            raise Exception(_("Can't choose a child as parent!"))
        super(self.__class__, self).save(*args, **kwargs)

    # @property
    def link(self, request=None):
        if self.url:
            return self.url
        elif self.webpath: # pragma: no cover
            # does it have sense?
            # if self.publication:
            # ctx_webpath = self.publication.get_publication_context(webpath=self.webpath)
            # return ctx_webpath.url if ctx_webpath else ''
            # else:
            # return self.webpath.get_full_path()
            return self.webpath.get_site_path(request)
        else: # pragma: no cover
            return ''

    @staticmethod
    def _i18n_prefetch(lang):
        i18n = NavigationBarItemLocalization.objects.filter(language=lang,
                                                            is_active=True)\
                                                    .order_by('pk')
        return Prefetch('navigationbaritemlocalization_set',
                        queryset=i18n,
                        to_attr='_i18n')

    @classmethod
    def load_tree(cls, menu_id, lang=settings.LANGUAGE, only_active=True):
        """
        loads all the items of a menu with a fixed number of queries
        and returns them grouped by parent_id (None for root items)
        """
        items = cls.objects.filter(menu_id=menu_id)
        if only_active:
            items = items.filter(is_active=True)
        items = items.select_related('parent', 'menu',
                                     'webpath__site', 'webpath__alias')\
                     .prefetch_related(cls._i18n_prefetch(lang))\
                     .order_by('order')
        tree = {}
        for item in items:
            tree.setdefault(item.parent_id, []).append(item)
        return tree

    @classmethod
    def load_localized_tree(cls, menu_id, lang=settings.LANGUAGE, trees=None):
        """
        loads the active tree of a menu, localized in lang.
        Every item keeps a reference to "trees" (a dict lang: tree,
        shared by all the items loaded together), so that
        get_childs() and has_childs() don't hit the database
        """
        trees = {} if trees is None else trees
        tree = cls.load_tree(menu_id=menu_id, lang=lang, only_active=True)
        for childs in tree.values():
            for item in childs:
                item._apply_localization(item._i18n[0] if item._i18n else None,
                                         lang)
                item._trees = trees
        trees[lang] = tree
        return tree

    def _get_tree(self, lang):
        trees = getattr(self, '_trees', None)
        if trees is None:
            # self wasn't loaded with a tree: the new tree is shared
            # only with the loaded items, not kept on self
            # (it could become stale on a long living instance)
            trees = {}
        if lang not in trees:
            self.load_localized_tree(menu_id=self.menu_id,
                                     lang=lang,
                                     trees=trees)
        return trees[lang]

    def _apply_localization(self, i18n, lang):
        if i18n:
            self.name = i18n.name
            self.url = i18n.url or self.url
            self.language = lang
        else:
            self.language = None
        return self

    def localized(self, lang=settings.LANGUAGE, **kwargs):
        i18n = NavigationBarItemLocalization.objects.filter(item=self,
                                                            language=lang,
                                                            is_active=True)\
                                                    .first()
        return self._apply_localization(i18n, lang)

    def serialize(self, lang=settings.LANGUAGE, deep=False,
                  level=0, only_active=True, tree=None):
        data = dict(
            id=self.pk,
            menu_id=self.menu_id,
            parent_id=getattr(self.parent, 'pk', None),
            parent_name=getattr(self.parent, 'name', None),
            name=self.name,
            url=self.url,
            publication_id=self.publication_id if self.publication else None,
            webpath_id=self.webpath_id if self.webpath else None,
            link=self.link(),
            is_active=self.is_active,
            order=self.order,
            level=level,
        )
        if deep:
            if tree is None:
                tree = self.load_tree(menu_id=self.menu_id,
                                      lang=lang,
                                      only_active=only_active)
            data['childs'] = []
            for child in tree.get(self.pk, []):
                child._apply_localization(child._i18n[0] if child._i18n else None,
                                          lang)
                ser_child = child.serialize(lang=lang, deep=deep,
                                            level=level + 1,
                                            only_active=only_active,
                                            tree=tree)
                data['childs'].append(ser_child)
        return data

    def get_childs(self,
                   lang=settings.LANGUAGE,
                   only_active=True,
                   exclude=None):
        if not self.pk:
            return None

        if only_active:
            # the whole active tree of the menu is loaded once per language
            # and shared with the returned items: get_childs() on them
            # doesn't hit the database
            childs = [i for i in self._get_tree(lang).get(self.pk, [])
                      if not exclude or i.pk != exclude.pk]
            # keep returning a queryset (as callers and templates expect),
            # with its result cache already filled with the preloaded items
            items = NavigationBarItem.objects.filter(pk__in=[i.pk for i in childs])\
                                             .order_by('order')
            items._result_cache = childs
            items._prefetch_done = True
            return items

        items = NavigationBarItem.objects.filter(parent=self,
                                                 menu_id=self.menu_id)
        if exclude:
            items = items.exclude(pk=exclude.pk)

        # localizations in a single query instead of one per item
        items = items.select_related('parent', 'menu')\
                     .prefetch_related(self._i18n_prefetch(lang))\
                     .order_by('order')
        # evaluates the queryset: localized items stay in its result cache
        for item in items:
            item._apply_localization(item._i18n[0] if item._i18n else None,
                                     lang)
        return items

    def item_in_childs(self, item):
        """
        tells us if a menu item is in self childs tree
        """
        if not item or not self.pk or not item.pk: return False
        # whole menu structure in a single query
        childs_map = {}
        for pk, parent_id in NavigationBarItem.objects\
                                              .filter(menu_id=self.menu_id)\
                                              .values_list('pk', 'parent_id'):
            childs_map.setdefault(parent_id, []).append(pk)
        stack = list(childs_map.get(self.pk, []))
        visited = set()
        while stack:
            pk = stack.pop()
            if pk == item.pk: return True
            if pk in visited: continue
            visited.add(pk)
            stack.extend(childs_map.get(pk, []))
        return False

    def get_menu(self):
        return self.menu

    def _preloaded_childs(self):
        """
        active childs from an already loaded tree (any language),
        None if no tree is loaded
        """
        trees = getattr(self, '_trees', None)
        if not trees:
            return None
        return next(iter(trees.values())).get(self.pk, [])

    def has_childs(self):
        childs = self._preloaded_childs()
        if childs is not None:
            return bool(childs)
        return NavigationBarItem.objects.filter(is_active=True,
                                                parent=self,
                                                menu_id=self.menu_id).exists()

    def childs_count(self):
        childs = self._preloaded_childs()
        if childs is not None:
            return len(childs)
        return NavigationBarItem.objects.filter(is_active=True,
                                                parent=self,
                                                menu_id=self.menu_id).count()

    def get_siblings_count(self):
        count = NavigationBarItem.objects.filter(parent=self.parent,
                                                 is_active=True).count()
        return count

    def is_lockable_by(self, user):
        item = self.menu
        permission = check_user_permission_on_object(user=user, obj=item)
        return permission['granted']

    def __str__(self):
        return '{}: {} ({})'.format(self.menu,
                                    self.name,
                                    getattr(self.parent, 'name', ''))


class NavigationBarItemLocalization(ActivableModel, TimeStampedModel,
                                    CreatedModifiedBy):
    item = models.ForeignKey(NavigationBarItem,
                             on_delete=models.CASCADE)
    language = models.CharField(choices=_lang_choices,
                                max_length=12, default='en')
    name = models.CharField(max_length=100)
    url = models.CharField(help_text=_("url"),
                           default='', blank=True, max_length=2048)

    class Meta:
        verbose_name_plural = _("Context Navigation Menu Item Localizations")

    def is_lockable_by(self, user):
        item = self.item.menu
        permission = check_user_permission_on_object(user=user, obj=item)
        return permission['granted']

    def __str__(self):
        return '{} - {}'.format(self.item, self.language)
