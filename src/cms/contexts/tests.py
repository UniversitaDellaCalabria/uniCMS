import datetime
import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext

from . exceptions import ReservedWordException
from . models import *
from . settings import *
from . templatetags.unicms_contexts import *
from . utils import sanitize_path

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


class ContextUnitTest(TestCase):

    def setUp(self):
        pass


    @classmethod
    def create_user(cls, **kwargs):
        data =  {'username': 'foo',
                 'first_name': 'foo',
                 'last_name': 'bar',
                 'email': 'that@mail.org'}
        for k,v in kwargs.items():
            data[k] = v
        user = get_user_model().objects.create(**data)
        return user


    @classmethod
    def create_website(cls, **kwargs):
        kwargs = kwargs or dict(name='example.org',
                                domain='example.org',
                                is_active=True)
        website = WebSite.objects.filter(**kwargs).first() or \
                  WebSite.objects.create(**kwargs)
        return website


    @classmethod
    def create_webpath(cls, **kwargs):
        data = {'site': cls.create_website(),
                'name': "Example WebPath",
                'parent': None,
                'alias': None,
                'alias_url': '',
                'path': '/',
                'is_active': True}
        for k,v in kwargs.items():
            data[k] = v
        obj = WebPath.objects.create(**data)
        return obj


    @classmethod
    def create_editorialboard_user(cls, **kwargs):
        data = {'user': cls.create_user() if not kwargs.get('user') else kwargs['user'],
                'permission': 1,
                'webpath': kwargs.get('webpath') or cls.create_webpath(path=datetime.datetime.now().strftime("%f")),
                'is_active': True}
        for k,v in kwargs.items():
            if k == 'webpath': continue
            data[k] = v
        obj = EditorialBoardEditors.objects.create(**data)
        obj.serialize()
        return obj


    def test_webpath(self):
        webpath = self.create_webpath()
        webpath.__str__()
        assert webpath.split() == ['/']

        # test without alias
        assert not webpath.is_alias
        assert not webpath.redirect_url

        assert webpath.get_full_path() == \
            sanitize_path(f'/{CMS_PATH_PREFIX}/{webpath.path}')

        # test reserved words
        webpath.path = 'that/contents/news/view'
        try:
            webpath.save()
        except Exception as e:
            assert isinstance(e, ReservedWordException)

        # test split
        webpath.path = '/test/io'
        webpath.save()
        res = webpath.split()
        assert isinstance(res, list) and len(res) > 1

        webpath.delete()

    def test_same_of_existent_webpath(self):
        webpath = self.create_webpath()
        kwargs =  {'name': webpath.name,
                   'parent': webpath.parent,
                   'path': webpath.path,
                   'is_active': True}
        try:
            WebPath.objects.create(**kwargs)
        except Exception as e:
            assert e

    def test_parented_webpath(self):
        webpath = self.create_webpath()
        kwargs =  {'name': "Example WebPath child1",
                   'parent': webpath,
                   'path': 'child1/',
                   'is_active': True}
        webpath2 = WebPath.objects.create(**kwargs)
        assert webpath2.get_full_path() == \
            sanitize_path(f'/{CMS_PATH_PREFIX}/{webpath.path}/{webpath2.path}')

        # covers child updates
        webpath.save()

        try:
            webpath.parent = webpath
            webpath.save()
        except Exception as e:
            assert e

    def test_aliased_webpath(self):
        webpath = self.create_webpath()
        kwargs =  {'name': "Example WebPath alias",
                   'alias': webpath,
                   'path': 'alias/',
                   'is_active': True}
        webpath2 = WebPath.objects.create(**kwargs)
        assert webpath2.get_full_path() == \
            sanitize_path(f'/{CMS_PATH_PREFIX}/{webpath.path}')

        assert webpath2.redirect_url == webpath.get_full_path()

        # change to a third party url
        _url = 'http://example.org'
        webpath2.alias_url = _url
        webpath2.alias = None
        assert webpath2.redirect_url == _url == webpath2.get_full_path()

        try:
            webpath.alias = webpath
            webpath.save()
        except Exception as e:
            assert e

    def test_editorialboard_user(self):
        ebe = self.create_editorialboard_user()
        ebe.__str__()

        perm_dict = dict(CMS_CONTEXT_PERMISSIONS)

        ebe_q = dict(webpath = ebe.webpath, user = ebe.user)

        for i in range(1,8):
            # test some permissions
            perm = EditorialBoardEditors.get_permission(**ebe_q)
            logger.debug(f'User {ebe.user} {perm_dict[perm]}')
            ebe.permission += 1
            ebe.save()

        # test parent permissions
        ebe_q['check_all'] = 1
        ebe.permission = 1
        ebe.webpath = None
        ebe.save()

        perm = EditorialBoardEditors.get_permission(**ebe_q)
        assert perm

        # test parent permissions
        parent = self.create_webpath(path="path-1")
        webpath = self.create_webpath(path="path-2", parent=parent)
        user = ebe.user
        ebe.delete()
        parent_ebe = self.create_editorialboard_user(user=user,
                                                     permission=2,
                                                     webpath=parent)
        EditorialBoardEditors.get_permission(user=user, webpath=webpath)

        # test no permission webpath
        webpath = self.create_webpath(path="path-3")
        EditorialBoardEditors.get_permission(user=user, webpath=webpath, check_all=False)


    # start Template tags tests
    def tests_templatetags_breadcrumbs(self):
        webpath = self.create_webpath()
        kwargs =  {'name': "Example WebPath child1",
                   'parent': webpath,
                   'path': 'child1/',
                   'is_active': True}
        webpath2 = WebPath.objects.create(**kwargs)
        breadc = breadcrumbs(webpath=webpath2)
        assert webpath.get_full_path() in breadc
        assert webpath2.get_full_path() in breadc

    # Template tag
    def tests_templatetags_cms_sites(self):
        self.create_website()
        assert len(cms_sites()) == 1

    # Template tag
    def tests_templatetags_call(self):
        webpath = self.create_webpath()
        assert call(webpath, 'split')

    # Template tag
    def tests_templatetags_language_menu(self):
        req = RequestFactory().get('/')
        template_context = dict(request=req)
        lm = language_menu(context=template_context)
        assert lm and isinstance(lm, dict)
    # end Template tags tests


class WebPathTreeQueriesUnitTest(TestCase):

    def setUp(self):
        self.root = ContextUnitTest.create_webpath(name='root', path='/')
        self.nodes = [self.root]
        parent = self.root
        for i in range(5):
            parent = ContextUnitTest.create_webpath(name=f'level {i}',
                                                    path=f'level-{i}',
                                                    parent=parent)
            self.nodes.append(parent)
        self.leaf = parent
        self.user = ContextUnitTest.create_user(username='tree-editor')

    def _fresh(self, webpath):
        return WebPath.objects.select_related('site', 'alias__site')\
                              .get(pk=webpath.pk)

    def _permission(self, webpath, **kwargs):
        return EditorialBoardEditors.get_permission(webpath=self._fresh(webpath),
                                                    user=self.user,
                                                    **kwargs)

    def test_get_ancestors(self):
        leaf = self._fresh(self.leaf)
        with self.assertNumQueries(1):
            ancestors = leaf.get_ancestors()
        self.assertEqual(ancestors, list(reversed(self.nodes[:-1])))
        # already loaded
        with self.assertNumQueries(0):
            leaf.get_ancestors()
            leaf.parent.parent.site
        self.assertEqual(self._fresh(self.root).get_ancestors(), [])

    def test_get_ancestors_partially_loaded(self):
        # parent already loaded: its ancestors are loaded with one query
        leaf = WebPath.objects.select_related('parent').get(pk=self.leaf.pk)
        with self.assertNumQueries(1):
            ancestors = leaf.get_ancestors()
        self.assertEqual(ancestors, list(reversed(self.nodes[:-1])))

    def test_get_ancestors_stale_fullpath(self):
        # ancestors not found by fullpath are loaded lazily
        WebPath.objects.filter(pk=self.nodes[2].pk).update(fullpath='/stale/')
        leaf = self._fresh(self.leaf)
        self.assertEqual(leaf.get_ancestors(), list(reversed(self.nodes[:-1])))

    def test_preload_ancestors_aliases(self):
        alias = ContextUnitTest.create_webpath(name='alias', path='alias',
                                               parent=self.leaf)
        aliased = ContextUnitTest.create_webpath(name='aliased', path='aliased',
                                                 parent=self.nodes[1],
                                                 alias=alias)
        aliased = self._fresh(aliased)
        # aliased ancestors + alias ancestors
        with self.assertNumQueries(2):
            WebPath.preload_ancestors([aliased])
        with self.assertNumQueries(0):
            self.assertEqual(aliased.alias.get_ancestors()[0], self.leaf)
            self.assertEqual(aliased.get_ancestors()[0], self.nodes[1])

    def test_breadcrumbs_queries(self):
        leaf = self._fresh(self.leaf)
        with self.assertNumQueries(1):
            html = breadcrumbs(webpath=leaf)
        for node in self.nodes:
            self.assertIn(node.get_full_path(), html)

    def test_get_access_level(self):
        # default access ('1') is inherited from the ancestors
        self.assertEqual(self._fresh(self.leaf).get_access_level(), '0')
        WebPath.objects.filter(pk=self.nodes[1].pk).update(access='2')
        leaf = self._fresh(self.leaf)
        with self.assertNumQueries(1):
            self.assertEqual(leaf.get_access_level(), '2')
        self.assertEqual(self._fresh(self.root).get_access_level(), '0')

    def test_get_permission(self):
        self.assertEqual(EditorialBoardEditors.get_permission(webpath=None,
                                                              user=self.user), -1)
        # no permissions
        self.assertEqual(self._permission(self.leaf), -1)
        # global permission
        EditorialBoardEditors.objects.create(user=self.user, permission=1,
                                             webpath=None, is_active=True)
        self.assertEqual(self._permission(self.leaf), 1)
        self.assertEqual(self._permission(self.leaf, check_all=False), -1)
        # permission on descendants in an ancestor
        EditorialBoardEditors.objects.create(user=self.user, permission=7,
                                             webpath=self.nodes[1],
                                             is_active=True)
        self.assertEqual(self._permission(self.leaf), 7)
        self.assertEqual(self._permission(self.nodes[1]), 7)
        self.assertEqual(self._permission(self.root), 1)
        # zero values in the ancestors are ignored
        EditorialBoardEditors.objects.create(user=self.user, permission=0,
                                             webpath=self.nodes[4],
                                             is_active=True)
        self.assertEqual(self._permission(self.leaf), 7)
        self.assertEqual(self._permission(self.nodes[4]), 0)
        self.assertEqual(self._permission(self.nodes[4], consider_zero=False), 7)
        # the nearest ancestor with a permission decides,
        # even if it isn't a permission on descendants
        EditorialBoardEditors.objects.create(user=self.user, permission=3,
                                             webpath=self.nodes[3],
                                             is_active=True)
        self.assertEqual(self._permission(self.leaf), 1)
        self.assertEqual(self._permission(self.leaf, check_all=False), -1)
        # webpath permission: the highest one, inactive ones ignored
        for permission, is_active in ((2, True), (4, True), (6, False)):
            EditorialBoardEditors.objects.create(user=self.user,
                                                 permission=permission,
                                                 webpath=self.leaf,
                                                 is_active=is_active)
        self.assertEqual(self._permission(self.leaf), 4)
        # superuser
        self.user.is_superuser = True
        self.assertEqual(self._permission(self.leaf), 7)

    def test_get_permission_queries(self):
        EditorialBoardEditors.objects.create(user=self.user, permission=7,
                                             webpath=self.root, is_active=True)
        leaf = self._fresh(self.leaf)
        # permissions + ancestors, regardless of the tree depth
        with self.assertNumQueries(2):
            self.assertEqual(EditorialBoardEditors.get_permission(webpath=leaf,
                                                                  user=self.user), 7)
        # permission on the webpath: ancestors are not needed
        with self.assertNumQueries(1):
            self.assertEqual(EditorialBoardEditors.get_permission(webpath=self.root,
                                                                  user=self.user), 7)

    def test_serializer_queries(self):
        from . serializers import WebPathSerializer
        # content type cache
        WebPathSerializer(self._fresh(self.root)).data
        leaf = self._fresh(self.leaf)
        with self.assertNumQueries(1):
            data = WebPathSerializer(leaf).data
        depth, node = 0, data
        while isinstance(node['parent'], dict):
            node, depth = node['parent'], depth + 1
        self.assertEqual(depth, 5)
        self.assertEqual(node['id'], self.root.pk)

        items = list(WebPath.objects.filter(pk__in=[n.pk for n in self.nodes])
                                    .select_related('site', 'alias__site'))
        with self.assertNumQueries(1):
            data = WebPathSerializer(items, many=True).data
        self.assertEqual(len(data), len(self.nodes))

    def test_save_updates_childs(self):
        node = self._fresh(self.nodes[1])
        node.path = 'renamed'
        node.save()
        for child in self.nodes[2:]:
            self.assertTrue(WebPath.objects.get(pk=child.pk)
                                           .fullpath.startswith('/renamed/'))
        self.assertEqual(WebPath.objects.get(pk=self.leaf.pk).fullpath,
                         '/renamed/level-1/level-2/level-3/level-4/')

    def test_save_without_tree_changes(self):
        # childs are not saved again if fullpath and site don't change
        node = self._fresh(self.nodes[1])
        node.name = 'new name'
        with CaptureQueriesContext(connection) as node_ctx:
            node.save()
        leaf = self._fresh(self.leaf)
        leaf.name = 'new name'
        with CaptureQueriesContext(connection) as leaf_ctx:
            leaf.save()
        self.assertEqual(len(node_ctx), len(leaf_ctx))
