import logging

from django.test import TestCase
from django.utils import timezone

from cms.medias.tests import MediaUnitTest

from . models import Carousel, CarouselItem, CarouselItemLink, CarouselItemLinkLocalization, CarouselItemLocalization


logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


class CarouselUnitTest(TestCase):

    def setUp(cls):
        pass

    @classmethod
    def create_carousel(cls, **kwargs):
        data = {'name': 'carousel1',
                'description': 'blah blah',
                'is_active': 1}
        for k,v in kwargs.items():
            data[k] = v
        obj = Carousel.objects.create(**data)
        return obj


    @classmethod
    def create_carousel_item(cls, carousel_data={}, **kwargs):
        if carousel_data:
            carousel = cls.create_carousel(**carousel_data)
        else:
            carousel = cls.create_carousel()
        data = {'carousel': carousel,
                'heading': 'heading',
                'pre_heading': 'pre heading',
                'image': MediaUnitTest.create_media(),
                'description': 'blah blah',
                'is_active': 1}
        for k,v in kwargs.items():
            data[k] = v
        obj = CarouselItem.objects.create(**data)
        return obj


    @classmethod
    def create_carousel_item_localization(cls,
                                  carousel_data={},
                                  carousel_data_item={},
                                  **kwargs):
        carousel_item = cls.create_carousel_item(carousel_data=carousel_data,
                                                  **carousel_data_item)
        data = {'carousel_item': carousel_item,
                'language': 'en',
                'pre_heading': 'pre heading eng',
                'heading': 'heading en',
                'description': '',
                'is_active': 1}
        for k,v in kwargs.items():
            data[k] = v
        obj = CarouselItemLocalization.objects.create(**data)
        return obj


    @classmethod
    def create_carousel_item_link(cls,
                                  carousel_data={},
                                  carousel_data_item={},
                                  **kwargs):
        carousel_item = cls.create_carousel_item(carousel_data=carousel_data,
                                                 **carousel_data_item)
        data = {'carousel_item': carousel_item,
                'title': 'pre heading',
                'url': '/that/url',
                'is_active': 1}
        for k,v in kwargs.items():
            data[k] = v
        obj = CarouselItemLink.objects.create(**data)
        return obj


    @classmethod
    def create_carousel_item_link_localization(cls,
                                               carousel_data={},
                                               carousel_data_item={},
                                               carousel_data_item_link={},
                                               **kwargs):
        carousel_item_link = cls.create_carousel_item_link(carousel_data=carousel_data,
                                                           carousel_data_item=carousel_data_item,
                                                           **carousel_data_item_link)
        data = {'carousel_item_link': carousel_item_link,
                'language': 'en',
                'title': 'title',
                'url': 'https://url.url',
                'is_active': 1}
        for k,v in kwargs.items():
            data[k] = v
        obj = CarouselItemLinkLocalization.objects.create(**data)
        return obj


    def test_carousel_localization(self):
        carousel_item_localization = self.create_carousel_item_localization()
        carousel_item_localization.__str__()

        carousel_item = carousel_item_localization.carousel_item
        carousel = carousel_item.carousel
        carousel.__str__()

        carousel_item_link = CarouselItemLink.objects.create(**{'carousel_item': carousel_item,
                                                              'title': 'pre heading',
                                                              'url': '/that/url',
                                                              'is_active': 1})
        CarouselItemLinkLocalization.objects.create(**{'carousel_item_link': carousel_item_link,
                                                     'language': 'en',
                                                     'title': 'title',
                                                     'url': 'https://url.url',
                                                     'is_active': 1})
        carousel.get_items()

        carousel_item.__str__()
        carousel_item.get_links()
        carousel_item.localized(lang='en')


    def test_carousel_link(self):
        carousel_item_link = self.create_carousel_item_link()
        carousel_item_link.__str__()
        carousel_item_link.get_title()

        loc = CarouselItemLinkLocalization.\
                objects.create(carousel_item_link=carousel_item_link,
                               language = 'en',
                               title = 'title',
                               is_active = True)
        loc.__str__()


    # test template tags
    # def test_load_carousel(self):
        # needs page


class CarouselQueriesUnitTest(TestCase):

    def setUp(self):
        self.carousel = CarouselUnitTest.create_carousel()
        self.media = MediaUnitTest.create_media()
        self.media_it = MediaUnitTest.create_media(title='media it')

    def _add_item(self, n, links=2):
        item = CarouselItem.objects.create(carousel=self.carousel,
                                           heading=f'heading {n}',
                                           image=self.media,
                                           order=n,
                                           is_active=True)
        CarouselItemLocalization.objects.create(carousel_item=item,
                                                language='it',
                                                heading=f'titolo {n}',
                                                image=self.media_it,
                                                is_active=True)
        for l in range(links):
            link = CarouselItemLink.objects.create(carousel_item=item,
                                                   title=f'link {n}.{l}',
                                                   url='/that/url',
                                                   order=l,
                                                   is_active=True)
            CarouselItemLinkLocalization.objects.create(carousel_item_link=link,
                                                        language='it',
                                                        title=f'collegamento {n}.{l}',
                                                        url='/it/url',
                                                        is_active=True)
        return item

    def test_get_items_queries(self):
        for n in range(4):
            self._add_item(n)
        # items, item localizations, links, link localizations
        with self.assertNumQueries(4):
            items = self.carousel.get_items(lang='it')
            # images are already loaded
            images = [(i.image.title, i.mobile_image) for i in items]
        self.assertEqual([i.heading for i in items],
                         ['titolo 0', 'titolo 1', 'titolo 2', 'titolo 3'])
        self.assertEqual(images[0], ('media it', None))
        self.assertEqual([l.title for l in items[0].links],
                         ['collegamento 0.0', 'collegamento 0.1'])
        self.assertEqual(items[0].links[0].url, '/it/url')

    def test_get_items_not_localized(self):
        self._add_item(0, links=1)
        items = self.carousel.get_items(lang='fr')
        self.assertEqual(items[0].heading, 'heading 0')
        self.assertEqual(items[0].image, self.media)
        self.assertEqual(items[0].links[0].title, 'link 0.0')

    def test_get_items_filters(self):
        item = self._add_item(0)
        item.date_end = timezone.localtime() - timezone.timedelta(hours=1)
        item.save()
        inactive = self._add_item(1)
        inactive.is_active = False
        inactive.save()
        CarouselItemLink.objects.filter(carousel_item=self._add_item(2),
                                        order=1).update(is_active=False)
        items = self.carousel.get_items(lang='it')
        self.assertEqual([i.heading for i in items], ['titolo 2'])
        self.assertEqual([l.title for l in items[0].links], ['collegamento 2.0'])
