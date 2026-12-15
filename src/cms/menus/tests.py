import logging

from django.test import TestCase

from . models import NavigationBar, NavigationBarItem, NavigationBarItemLocalization


logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


class MenuUnitTest(TestCase):

    def setUp(self):
        pass

    @classmethod
    def create_menu(cls, **kwargs):
        if not kwargs:
            kwargs =  {'name': 'main menu',
                       'is_active': 1}
        obj = NavigationBar.objects.create(**kwargs)
        return obj


    @classmethod
    def create_menu_item(cls, **kwargs):
        menu = cls.create_menu()
        data = {'menu': menu,
                # 'parent_id': None,
                'name': 'Didattica',
                'url': 'http://example.org',
                # 'publication_id': None,
                # 'webpath_id': None,
                'is_active': True}
        for k,v in kwargs.items():
            data[k] = v
        obj = NavigationBarItem.objects.create(**data)
        return obj


    @classmethod
    def test_menu(cls):
        menu = cls.create_menu()

        menu.__str__()

        menu.get_items(lang='en')
        menu.serialize(lang='en')

        # TODO - import json menu items
        list_of_dict = [{}]
        menu.import_childs(list_of_dict)


    @classmethod
    def test_menu_item(cls):
        menu_item = cls.create_menu_item()
        menu_item.__str__()

        menu_item.link()
        menu_item.localized(lang='en')
        menu_item.serialize(lang='en')
        menu_item.get_childs(lang='en')

        menu_item.has_childs()
        menu_item.childs_count()
        menu_item.get_siblings_count()

        menu_loc = NavigationBarItemLocalization.objects.create(
                        item = menu_item,
                        language = 'en',
                        name = 'menu item eng'
        )
        menu_loc.__str__()


from cms.contexts.tests import ContextUnitTest


class MenuTreeQueriesUnitTest(TestCase):

    def setUp(self):
        self.menu = NavigationBar.objects.create(name='menu', is_active=True)
        self.webpath = ContextUnitTest.create_webpath(path='menu-path')
        self.root = NavigationBarItem.objects.create(menu=self.menu, name='root',
                                                     url='https://example.org',
                                                     order=1, is_active=True)
        self.child = NavigationBarItem.objects.create(menu=self.menu, name='child',
                                                      parent=self.root,
                                                      webpath=self.webpath,
                                                      order=1, is_active=True)
        self.inactive = NavigationBarItem.objects.create(menu=self.menu, name='inactive',
                                                         parent=self.root,
                                                         order=2, is_active=False)
        self.grandchild = NavigationBarItem.objects.create(menu=self.menu, name='grandchild',
                                                           parent=self.child,
                                                           is_active=True)

    def test_childs(self):
        self.assertEqual(list(self.root.get_childs()), [self.child])
        self.assertEqual(list(self.root.get_childs(only_active=False)),
                         [self.child, self.inactive])
        self.assertEqual(list(self.root.get_childs(only_active=False,
                                                   exclude=self.child)),
                         [self.inactive])
        # unsaved item
        self.assertIsNone(NavigationBarItem(menu=self.menu, name='new').get_childs())

    def test_childs_queries(self):
        # one query for the items, one for their localizations,
        # regardless of the number of childs
        for i in range(5):
            item = NavigationBarItem.objects.create(menu=self.menu,
                                                    parent=self.root,
                                                    name=f'extra {i}',
                                                    is_active=True)
            NavigationBarItemLocalization.objects.create(item=item,
                                                         language='it',
                                                         name=f'extra it {i}',
                                                         is_active=True)
        with self.assertNumQueries(2):
            childs = list(self.root.get_childs(lang='it'))
        self.assertEqual(len(childs), 6)
        self.assertIn('extra it 0', [c.name for c in childs])
        # items without localization keep their name
        self.assertIn('child', [c.name for c in childs])

    def test_localization(self):
        NavigationBarItemLocalization.objects.create(item=self.child, language='it',
                                                     name='figlio',
                                                     url='https://example.org/it',
                                                     is_active=True)
        NavigationBarItemLocalization.objects.create(item=self.grandchild,
                                                     language='it',
                                                     name='nipote',
                                                     is_active=True)
        childs = self.root.get_childs(lang='it')
        self.assertEqual([c.name for c in childs], ['figlio'])
        self.assertEqual(childs[0].url, 'https://example.org/it')
        self.assertEqual(childs[0].language, 'it')
        # all levels of the serialized tree are localized
        data = self.menu.serialize(lang='it')
        # root without localization keeps its name
        self.assertEqual(data['childs'][0]['name'], 'root')
        self.assertEqual(data['childs'][0]['childs'][0]['name'], 'figlio')
        self.assertEqual(data['childs'][0]['childs'][0]['childs'][0]['name'],
                         'nipote')
        data = self.root.serialize(lang='it', deep=True)
        self.assertEqual(data['childs'][0]['childs'][0]['name'], 'nipote')

    def test_serialize(self):
        data = self.menu.serialize()
        root = data['childs'][0]
        # inactive child is excluded
        self.assertEqual([c['name'] for c in root['childs']], ['child'])
        child = root['childs'][0]
        self.assertEqual(child['parent_id'], self.root.pk)
        self.assertEqual(child['level'], 1)
        self.assertEqual(child['childs'][0]['name'], 'grandchild')
        self.assertEqual(child['childs'][0]['level'], 2)
        # inactive items included
        data = self.menu.serialize(only_active=False)
        names = [c['name'] for c in data['childs'][0]['childs']]
        self.assertEqual(names, ['child', 'inactive'])

    def test_serialize_localized_roots(self):
        NavigationBarItemLocalization.objects.create(item=self.root, language='it',
                                                     name='radice',
                                                     url='https://example.org/it',
                                                     is_active=True)
        data = self.menu.serialize(lang='it')
        self.assertEqual(data['childs'][0]['name'], 'radice')
        self.assertEqual(data['childs'][0]['url'], 'https://example.org/it')
        self.assertEqual(self.menu.serialize(lang='en')['childs'][0]['name'], 'root')

    def test_serialize_queries(self):
        # items + localizations, regardless of the tree size
        parent = self.grandchild
        for i in range(5):
            parent = NavigationBarItem.objects.create(menu=self.menu,
                                                      parent=parent,
                                                      name=f'level {i}',
                                                      webpath=self.webpath,
                                                      is_active=True)
        with self.assertNumQueries(2):
            data = self.menu.serialize(lang='it')
        node = data['childs'][0]['childs'][0]['childs'][0]
        for i in range(5):
            node = node['childs'][0]
            self.assertEqual(node['name'], f'level {i}')
            self.assertEqual(node['link'], self.webpath.get_site_path())

    def test_get_items_preloads_tree(self):
        NavigationBarItemLocalization.objects.create(item=self.root, language='it',
                                                     name='radice', is_active=True)
        NavigationBarItemLocalization.objects.create(item=self.grandchild,
                                                     language='it',
                                                     name='nipote', is_active=True)
        # tree (items + localizations) + root items
        with self.assertNumQueries(3):
            items = self.menu.get_items(lang='it', parent__isnull=True)
        self.assertEqual([i.name for i in items], ['radice'])
        # childs at any level come from the preloaded tree
        with self.assertNumQueries(0):
            childs = items[0].get_childs(lang='it')
            self.assertEqual([c.name for c in childs], ['child'])
            self.assertTrue(childs)
            self.assertEqual(childs.count(), 1)
            grandchilds = childs[0].get_childs(lang='it')
            self.assertEqual([c.name for c in grandchilds], ['nipote'])
            self.assertFalse(grandchilds[0].get_childs(lang='it'))
            self.assertFalse(items[0].get_childs(lang='it', exclude=self.child))
            # has_childs / childs_count from the preloaded tree
            self.assertTrue(items[0].has_childs())
            self.assertEqual(items[0].childs_count(), 1)
            self.assertFalse(grandchilds[0].has_childs())
        # another language (e.g. get_childs called in templates without
        # arguments): its tree is loaded once and shared by all the items
        with self.assertNumQueries(2):
            childs_en = items[0].get_childs(lang='en')
        self.assertEqual([c.name for c in childs_en], ['child'])
        with self.assertNumQueries(0):
            self.assertEqual([c.name for c in childs[0].get_childs(lang='en')],
                             ['grandchild'])
            self.assertEqual([c.name for c in childs_en[0].get_childs(lang='it')],
                             ['nipote'])
        # inactive items: read from database
        self.assertEqual([c.name for c in items[0].get_childs(lang='it',
                                                              only_active=False)],
                         ['child', 'inactive'])

    def test_get_childs_not_stale(self):
        # an item not loaded with a tree doesn't keep it
        self.assertEqual(list(self.grandchild.get_childs()), [])
        self.assertFalse(self.grandchild.has_childs())
        new = NavigationBarItem.objects.create(menu=self.menu, name='new',
                                               parent=self.grandchild,
                                               is_active=True)
        self.assertEqual(list(self.grandchild.get_childs()), [new])
        self.assertTrue(self.grandchild.has_childs())
        self.assertEqual(self.grandchild.childs_count(), 1)

    def test_get_childs_queries_on_childs(self):
        # childs of an item not loaded with a tree share the loaded tree
        with self.assertNumQueries(2):
            childs = self.root.get_childs()
        with self.assertNumQueries(0):
            self.assertTrue(childs[0].has_childs())
            self.assertEqual([c.name for c in childs[0].get_childs()],
                             ['grandchild'])

    def test_get_items_queries(self):
        for i in range(5):
            NavigationBarItem.objects.create(menu=self.menu, name=f'root {i}',
                                             is_active=True)
        with self.assertNumQueries(3):
            items = self.menu.get_items(lang='it', parent__isnull=True)
        self.assertEqual(len(items), 6)

    def test_item_in_childs(self):
        self.assertFalse(self.root.item_in_childs(None))
        self.assertTrue(self.root.item_in_childs(self.child))
        # inactive childs are included
        self.assertTrue(self.root.item_in_childs(self.inactive))
        # nested child
        self.assertTrue(self.root.item_in_childs(self.grandchild))
        self.assertFalse(self.child.item_in_childs(self.root))
        # leaf
        self.assertFalse(self.grandchild.item_in_childs(self.root))
        # unsaved items
        new = NavigationBarItem(menu=self.menu, name='new')
        self.assertFalse(new.item_in_childs(self.root))
        self.assertFalse(self.root.item_in_childs(new))

    def test_item_in_childs_queries(self):
        with self.assertNumQueries(1):
            self.assertTrue(self.root.item_in_childs(self.grandchild))

    def test_parent_loop(self):
        self.root.parent = self.grandchild
        with self.assertRaises(Exception):
            self.root.save()
