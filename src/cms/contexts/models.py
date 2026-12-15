import logging
import sys

from django.db import models
from django.db.models import Q
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.utils.translation import gettext_lazy as _

from cms.templates.models import ActivableModel, TimeStampedModel, CreatedModifiedBy

from . import settings as app_settings
from . exceptions import ReservedWordException
from . languages import LANGUAGES_ISO_639_1
from . utils import (append_slash, is_editor,
                     is_publisher, is_translator,
                     sanitize_path)


logger = logging.getLogger(__name__)

CMS_CONTEXT_PERMISSIONS = getattr(settings, 'CMS_CONTEXT_PERMISSIONS',
                                  app_settings.CMS_CONTEXT_PERMISSIONS)

CMS_PATH_PREFIX = getattr(settings, 'CMS_PATH_PREFIX', '')

ROBOTS_TAGS = getattr(settings, 'ROBOTS_TAGS',
                (
                    ('index, follow', 'index, follow'),
                    ('noindex, follow', 'noindex, follow'),
                    ('index, nofollow', 'index, nofollow'),
                    ('noindex, nofollow', 'noindex, nofollow'),
                )
            )

AUTH_USER_GROUPS = app_settings.AUTH_USER_GROUPS + getattr(settings, 'AUTH_USER_GROUPS', ())


if 'makemigrations' in sys.argv or 'migrate' in sys.argv: # pragma: no cover
    ROBOTS_TAGS = [('','-')]
    CMS_CONTEXT_PERMISSIONS = [(0,'-')]
    AUTH_USER_GROUPS = [('','-')]


class WebSite(ActivableModel):
    name = models.CharField(max_length=254, unique=True)
    domain = models.CharField(max_length=254, unique=True)
    lang = models.CharField(_('Language'),
                            max_length=2,
                            choices=(lambda: LANGUAGES_ISO_639_1)(),
                            blank=True, default='',
                            help_text=_('Do not choose anything to use the browser language'))

    class Meta:
        verbose_name_plural = _("Sites")

    def serialize(self):
        return {'id': self.pk,
                'name': self.name,
                'domain': self.domain,
                'is_active': self.is_active}

    def is_managed_by(self, user):
        if user.is_superuser: return True
        permissions = EditorialBoardEditors.objects.filter(webpath__site=self,
                                                           user=user,
                                                           is_active=True,
                                                           permission__gt=0)
        if permissions.exists():
            return True
        return False

    def __str__(self):
        return self.domain


class WebPath(ActivableModel, TimeStampedModel, CreatedModifiedBy):
    """
    A Page can belong to one or more Context
    A editor/moderator can belong to one or more Context
    The same for Page Templates
    """
    site = models.ForeignKey(WebSite,
                             null=True, blank=True,
                             on_delete=models.CASCADE)
    name = models.CharField(max_length=254)
    parent = models.ForeignKey('WebPath',
                               null=True, blank=True,
                               on_delete=models.CASCADE,
                               related_name="related_path",
                               help_text=_('path be prefixed with '
                                           'the parent one, on save'))
    alias = models.ForeignKey('WebPath',
                              null=True, blank=True,
                              on_delete=models.SET_NULL,
                              related_name="alias_path",
                              help_text=_('Alias that would be '
                                          'redirected to ...'))
    alias_url = models.TextField(max_length=2048, default='', blank=True)
    path = models.TextField(max_length=2048)
    fullpath = models.TextField(
        max_length=2048,
        default='',
        blank=True,
        help_text=_('final path prefixed with the parent path'),
    )
    meta_description = models.TextField(max_length=500, default='', blank=True)
    meta_keywords = models.TextField(max_length=100, default='', blank=True)
    robots = models.CharField(choices=ROBOTS_TAGS,
                              default='index, follow',
                              max_length=20)
    access = models.CharField(choices=AUTH_USER_GROUPS,
                              default='1',
                              max_length=50)

    class Meta:
        verbose_name_plural = _("Site Contexts (WebPaths)")
        ordering = ['fullpath']

    def split(self) -> list:
        """
        return splitted nodes in a list
        """
        path = sanitize_path(self.path)
        if path == '/':
            return ['/']
        return path.split('/')

    @property
    def is_alias(self):
        return True if (self.alias or self.alias_url) else False

    @property
    def redirect_url(self):
        """
        if this webpath is an alias this attribute
        will be valued with a redirect url
        """ # noqa
        if self.alias:
            return self.alias.get_full_path()
        return self.alias_url

    def get_full_path(self):
        if self.is_alias:
            return self.redirect_url
        url = f'/{CMS_PATH_PREFIX}{self.fullpath}'
        return sanitize_path(url)

    def get_absolute_url(self):
        # return self.get_full_path()
        return self.get_site_path()

    def get_site_path(self, request=None): # pragma: no cover
        """
        returns webpath full path with site domain
        """
        if self.is_alias:
            return self.redirect_url

        # ports to exclude
        excluded_ports = ["80", "443"]
        if request and request.META['SERVER_PORT'] not in excluded_ports:
            domain = f'{self.site.domain}:{request.META["SERVER_PORT"]}'
        else:
            domain = f'{self.site.domain}'
        path = sanitize_path(f'{domain}/{CMS_PATH_PREFIX}/{self.fullpath}')
        url = f'//{path}'
        return url

    def save(self, *args, **kwargs):

        # parent different from self
        if self.parent == self:
            raise Exception("Can't set himself as parent")

        # alias different from self
        if self.alias == self:
            raise Exception("Can't set himself as alias")

        # manage aliases
        # if self.alias:
            # self.site = self.alias.site

        # alias or alias_url
        if self.alias and self.alias_url: # pragma: no cover
            self.alias = None

        # store a correct fullpath
        self.path = append_slash(self.path)
        self.path = sanitize_path(self.path)
        if self.parent:
            self.site = self.parent.site
            # update fullpath
            fullpath = sanitize_path(f'{self.parent.fullpath}/{self.path}')
        # elif self.is_alias:
            # fullpath = self.redirect_url
        else:
            fullpath = self.path

        for reserved_word in settings.CMS_HANDLERS_PATHS:
            if reserved_word in fullpath:
                _msg = f'{fullpath} matches with the reserved word: {reserved_word}'
                raise ReservedWordException(_msg)

        if fullpath != self.fullpath:
            self.fullpath = fullpath
        existent = WebPath.objects.filter(site=self.site,
                                          fullpath=fullpath)\
            .exclude(pk=self.pk)\
            .first()
        if existent:
            raise Exception(f'Existent path "{self.fullpath}". Change it')

        super(WebPath, self).save(*args, **kwargs)
        # update also its childs, only if their fullpath or site
        # could be changed (the whole subtree is saved again)
        if self._tree_values_changed():
            for child_path in WebPath.objects.filter(parent=self):
                # avoid a query to load the parent of each child
                WebPath.parent.field.set_cached_value(child_path, self)
                child_path.save()
        self._loaded_tree_values = (self.fullpath, self.site_id)

    @classmethod
    def from_db(cls, db, field_names, values):
        instance = super().from_db(db, field_names, values)
        # values that affect the childs, to know on save if they changed
        instance._loaded_tree_values = (instance.__dict__.get('fullpath'),
                                        instance.__dict__.get('site_id'))
        return instance

    def _tree_values_changed(self):
        loaded = getattr(self, '_loaded_tree_values', None)
        return loaded != (self.fullpath, self.site_id)

    @staticmethod
    def _ancestors_fullpaths(fullpath):
        """
        a parent fullpath always ends with '/' and is a prefix
        of the child one: returns all the candidates
        """
        return [fullpath[:i + 1]
                for i, char in enumerate(fullpath[:-1])
                if char == '/']

    @classmethod
    def preload_ancestors(cls, webpaths):
        """
        loads with one query the ancestors of the given webpaths
        (and, with one more query for each level of aliases, the
        ancestors of their aliases) and puts them in the parent cache,
        so that walking up the tree doesn't hit the database.
        Ancestors not found (e.g. not updated fullpath) are still
        loaded lazily by Django
        """
        known = {}
        todo = [w for w in webpaths if w is not None]
        while todo:
            query = Q()
            for webpath in todo:
                known.setdefault(webpath.pk, webpath)
                # first node of the chain with a parent not loaded yet
                node, seen = webpath, set()
                while node.parent_id and cls.parent.is_cached(node) and node.pk not in seen:
                    seen.add(node.pk)
                    node = node.parent
                if node.parent_id and not cls.parent.is_cached(node):
                    query |= Q(site_id=node.site_id,
                               fullpath__in=cls._ancestors_fullpaths(node.fullpath))
            if query:
                for ancestor in cls.objects.filter(query)\
                                           .select_related('site', 'alias__site'):
                    known.setdefault(ancestor.pk, ancestor)
            for webpath in known.values():
                if webpath.parent_id in known and not cls.parent.is_cached(webpath):
                    cls.parent.field.set_cached_value(webpath, known[webpath.parent_id])
            # aliases are serialized with their ancestors too
            todo = []
            for webpath in list(known.values()):
                if webpath.alias_id and cls.alias.is_cached(webpath) and \
                   webpath.alias_id not in known:
                    todo.append(webpath.alias)
                    known[webpath.alias_id] = webpath.alias

    def get_ancestors(self):
        """
        list of the ancestors, from the parent to the root
        """
        WebPath.preload_ancestors([self])
        ancestors, seen, node = [], {self.pk}, self.parent
        while node and node.pk not in seen:
            ancestors.append(node)
            seen.add(node.pk)
            node = node.parent
        return ancestors

    def get_parent_fullpath(self):
        return self.parent.get_full_path() if self.parent else ''

    def is_localizable_by(self, user=None): #,obj=None, parent=False):
        if not user: return False
        if user.is_superuser: return True
        # item = self if not obj else obj
        # parent = self.parent if parent else self
        # eb_permission = EditorialBoardEditors.get_permission(parent, user)
        eb_permission = EditorialBoardEditors.get_permission(self, user)
        perms = is_translator(eb_permission)
        # if user has translator permissions
        if perms: return True
        # if user has not permissions, check locks
        elif perms is None:
            return EditorialBoardLockUser.check_for_locks(self, user)
        return False

    def is_editable_by(self, user=None): #, obj=None, parent=False):
        if not user: return False
        if user.is_superuser: return True
        # item = self if not obj else obj
        # parent = self.parent if parent else self
        eb_permission = EditorialBoardEditors.get_permission(self, user)
        perms = is_editor(eb_permission)
        # if user has editor permissions
        if perms:
            # check if permission is only for the owner
            if perms['only_created_by'] and self.created_by != user:
                return False
            # permission granted
            return True
        # if user has not permissions, check locks
        elif perms is None:
            return EditorialBoardLockUser.check_for_locks(self, user)
        return False

    def is_publicable_by(self, user=None): #, obj=None, parent=False):
        if not user: return False
        if user.is_superuser: return True
        # item = self if not obj else obj
        # parent = self.parent if parent else self
        # eb_permission = EditorialBoardEditors.get_permission(parent, user)
        eb_permission = EditorialBoardEditors.get_permission(self, user)
        perms = is_publisher(eb_permission)
        # if user has publisher permissions
        if perms:
            # check if permission is only for the owner
            if perms['only_created_by'] and self.created_by != user:
                return False
            # permission granted
            return True
        # if user has not permissions, check locks
        elif perms is None:
            return EditorialBoardLockUser.check_for_locks(self, user)
        return False


    def is_lockable_by(self, user):
        return self.is_publicable_by(user) #, parent=True)

    def get_access_level(self):
        if self.access == '1':
            if not self.parent_id:
                return '0'
            # inherited from the ancestors, loaded with a single query
            WebPath.preload_ancestors([self])
            return self.parent.get_access_level()
        for t in AUTH_USER_GROUPS:
            if self.access == t[0]:
                return self.access
        return '0'

    def __str__(self):
        return '{} @ {}{}'.format(self.name, self.site, self.get_full_path())


class EditorialBoardEditors(TimeStampedModel, CreatedModifiedBy, ActivableModel):
    """
    A Page can belong to one or more Context
    A editor/moderator can belong to one or more Context
    The same for Page Templates
    """
    user = models.ForeignKey(get_user_model(),
                             on_delete=models.CASCADE)
    permission = models.IntegerField(choices=CMS_CONTEXT_PERMISSIONS,
                                     default=0)
    webpath = models.ForeignKey(WebPath,
                                on_delete=models.CASCADE,
                                null=True, blank=True)

    class Meta:
        verbose_name_plural = _("Editorial Board Users")

    def serialize(self):
        return {'webpath': f'{self.webpath}',
                'permission': self.permission}

    @classmethod
    def get_permission(cls, webpath, user, check_all=True, consider_zero=True):
        # webpath and user must be true
        if not all((webpath, user)):
            return -1

        # return max value
        if user.is_superuser: return 7

        # all the user permissions with a single query:
        # the highest one for each webpath and the global one
        permissions = {}
        global_permission = None
        for webpath_id, permission in cls.objects.filter(user=user, is_active=True)\
                                                 .values_list('webpath_id', 'permission'):
            if webpath_id is None:
                if global_permission is None or permission > global_permission:
                    global_permission = permission
            elif permission > permissions.get(webpath_id, permission - 1):
                permissions[webpath_id] = permission

        webpath_permission = permissions.get(webpath.pk)
        if webpath_permission is not None:
            # consider zero value?
            if consider_zero and webpath_permission >= 0:
                return webpath_permission
            # or not
            if not consider_zero and webpath_permission > 0:
                return webpath_permission

        # search for user permissions in webpath parents:
        # the nearest parent with a permission greater than zero decides.
        # select only permissions on descendants (2,5,7)
        # refer cms.contexts.settings.CMS_CONTEXT_PERMISSIONS
        if permissions:
            for ancestor in webpath.get_ancestors():
                parent_permission = permissions.get(ancestor.pk)
                if parent_permission is not None and parent_permission > 0:
                    if parent_permission in (2, 5, 7):
                        return parent_permission
                    break

        # search for global permissions
        if check_all and global_permission is not None:
            return global_permission

        return -1

    def __str__(self):
        if self.webpath:
            return '{} {} in {}'.format(self.user, self.permission, self.webpath)
        else: # pragma: no cover
            return '{} {}'.format(self.user, self.permission)


class EditorialBoardLock(models.Model):
    content_type = models.ForeignKey(
        ContentType,
        on_delete=models.CASCADE,
        verbose_name=_("content type"),
        related_name="%(app_label)s_%(class)s_locked_items",
    )
    object_id = models.PositiveIntegerField()
    content_object = GenericForeignKey()
    locked_time = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = _("Editorial Board Locks")
        ordering = ('-locked_time',)

    def __str__(self): # pragma: no cover
        return f'{self.content_type} {self.object_id}'


class EditorialBoardLockUser(models.Model):
    lock = models.ForeignKey(EditorialBoardLock, on_delete=models.CASCADE)
    user = models.ForeignKey(get_user_model(), on_delete=models.CASCADE)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = _("Editorial Board Locks Owners")

    @classmethod
    def get_object_locks(cls, content_type, object_id):
        return cls.objects.filter(lock__content_type=content_type,
                                  lock__object_id=object_id)

    @classmethod
    def get_user_object_locks(cls, user, content_type, object_id):
        return cls.get_object_locks(content_type=content_type,
                                    object_id=object_id).filter(user=user)

    @classmethod
    def check_for_locks(cls, obj, user):
        # check for locks on object
        content_type = ContentType.objects.get_for_model(obj)
        locks = cls.get_object_locks(content_type=content_type,
                                     object_id=obj.pk)
        # if user is in lock user list, has permissions
        if locks.filter(user=user).exists(): return True
        # if there is not lock, return False
        return False # pragma: no cover

    def __str__(self): # pragma: no cover
        return f'{self.lock} {self.user}'


class EntryUsedBy(models.Model):
    content_type = models.ForeignKey(
        ContentType,
        on_delete=models.CASCADE,
        verbose_name=_("content type"),
        related_name="%(app_label)s_%(class)s_entry",
    )
    object_id = models.PositiveIntegerField()
    content_object = GenericForeignKey('content_type', 'object_id')

    used_by_content_type = models.ForeignKey(
        ContentType,
        on_delete=models.CASCADE,
        verbose_name=_("used by content type"),
        related_name="%(app_label)s_%(class)s_usedby",
    )
    used_by_object_id = models.PositiveIntegerField()
    used_by_content_object = GenericForeignKey('used_by_content_type',
                                               'used_by_object_id')
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = _("Entries Used By")

    @property
    def object(self): # pragma: no cover
        return self.content_object

    @property
    def used_by(self): # pragma: no cover
        return self.used_by_content_object

    def __str__(self): # pragma: no cover
        return (f'{self.content_type} {self.object_id} used by '
                f'{self.used_by_content_type} {self.used_by_object_id}')
