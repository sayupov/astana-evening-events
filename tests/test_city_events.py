import json
import unittest
from datetime import datetime

import city_events as ce


class CityEventsParserTests(unittest.TestCase):
    def setUp(self) -> None:
        self.now = datetime(2026, 12, 2, 10, 0, tzinfo=ce.TZ)

    def test_theatre_items_extracts_date_direct_url_and_deduplicates(self) -> None:
        html_page = """
        <h2 id="day-2026-12-02">ср, 2 декабря</h2>
        <article>
          <time>09:00</time>
          <h3><a href="/ru/astana/past">Прошедший спектакль</a></h3>
          <p><a href="/ru/astana/t">Театр</a></p>
        </article>
        <article>
          <time>19:00</time>
          <h3><a href="/ru/astana/astana-opera/turandot">Турандот</a><span>10+</span></h3>
          <p><a href="/ru/astana/astana-opera">Astana Opera</a> · Большой зал · Опера · на русском</p>
        </article>
        <article>
          <time>19:00</time>
          <h3><a href="/ru/astana/astana-opera/turandot-dup">Турандот (Astana Opera)</a><span>10+</span></h3>
          <p><a href="/ru/astana/astana-opera">Astana Opera</a> · Большой зал · Опера</p>
        </article>
        <h2 id="day-2026-12-03">чт, 3 декабря</h2>
        <article>
          <time>18:30</time>
          <h3><a href="/ru/astana/ballet/swan">Лебединое озеро</a><span>6+</span></h3>
          <p><a href="/ru/astana/ballet">Astana Ballet</a> · Балет</p>
        </article>
        """
        items = ce.theatre_items(html_page, self.now)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["title"], "Турандот")
        self.assertEqual(items[0]["when"], "сегодня, 19:00")
        self.assertEqual(items[0]["place"], "Astana Opera")
        self.assertIn("Опера", items[0]["about"])
        self.assertEqual(items[0]["url"], "https://teatr.kz/ru/astana/astana-opera/turandot")
        self.assertEqual(items[1]["when"], "завтра, 18:30")

    def test_cinema_items_extracts_genre_year_and_sorts_by_rating(self) -> None:
        html_page = """
        <html><head><style>.movieList_item{}</style></head><body>
        <div class="movieList_item movieItem">
          <a class="movieItem_title" href="https://www.kinoafisha.info/movies/101/">Фильм без рейтинга</a>
          <span class="movieItem_genres">комедия</span>
          <span class="movieItem_year">2026, Казахстан</span>
          <span class="mark_num">0.0</span>
        </div>
        <div class="movieList_item movieItem">
          <a class="movieItem_title" href="https://www.kinoafisha.info/movies/202/">Топ фильм</a>
          <span class="movieItem_genres">драма, триллер</span>
          <span class="movieItem_year">2026, США</span>
          <span class="mark_num">8.1</span>
        </div>
        </body></html>
        """
        items = ce.cinema_items(html_page)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["title"], "Топ фильм")
        self.assertEqual(items[0]["url"], "https://kz.kinoafisha.info/astana/movies/202/")
        self.assertIn("рейтинг 8.1", items[0]["about"])
        self.assertIn("драма, триллер", items[0]["about"])

    def test_astanakz_events_groups_and_filters_past(self) -> None:
        html_page = """
        <a href="/ru/events/11111111-1111-1111-1111-111111111111">
          <h5>Музеи и выставки</h5>
          <h3>Выставка Иеронима Босха</h3>
          <p>02 декабря 11:00 • Lumiere-Hall</p>
        </a>
        <a href="/ru/events/22222222-2222-2222-2222-222222222222">
          <h5>Театры</h5>
          <h3>Вечерний спектакль</h3>
          <p>02 декабря 19:00 • Театр Жастар</p>
        </a>
        <a href="/ru/events/33333333-3333-3333-3333-333333333333">
          <h5>Концерты</h5>
          <h3>Прошедший концерт</h3>
          <p>01 декабря 19:00 • Дворец Жастар</p>
        </a>
        """
        grouped = ce.parse_astanakz_events(html_page, self.now)
        self.assertEqual(len(grouped["ВЫСТАВКИ И ДРУГИЕ СОБЫТИЯ"]), 1)
        self.assertEqual(grouped["ВЫСТАВКИ И ДРУГИЕ СОБЫТИЯ"][0]["when"], "сегодня, 11:00")
        self.assertEqual(grouped["ВЫСТАВКИ И ДРУГИЕ СОБЫТИЯ"][0]["place"], "Lumiere-Hall")
        self.assertEqual(len(grouped["ТЕАТР"]), 1)
        self.assertEqual(grouped["ТЕАТР"][0]["title"], "Вечерний спектакль")

    def test_astanahub_events_prioritizes_astana_in_person_over_regional_online(self) -> None:
        payload = json.dumps({
            "results": [
                {
                    "title": {"ru": "Онлайн разбор | Шымкент"},
                    "slug": "shymkent-online",
                    "absolute_url": "https://astanahub.com/ru/event/shymkent-online",
                    "datetime_start": "2026-12-02T15:00:00+05:00",
                    "datetime_end": "2026-12-02T17:00:00+05:00",
                    "city": "Astana",
                    "event_format": "online",
                    "content": {"ru": "<p>Региональная сессия.</p>"},
                },
                {
                    "title": {"ru": "AI Engineering Summit Astana"},
                    "slug": "ai-summit-astana",
                    "absolute_url": "https://astanahub.com/ru/event/ai-summit-astana",
                    "datetime_start": "2026-12-03T10:00:00+05:00",
                    "datetime_end": "2026-12-03T18:00:00+05:00",
                    "city": "Astana",
                    "event_format": "offline",
                    "address": "Мәңгілік Ел 55/8, Astana Hub",
                    "content": {"ru": "<p>Конференция по ИИ-агентам.</p>"},
                },
                {
                    "title": {"ru": "Прошедшее событие"},
                    "slug": "past-event",
                    "absolute_url": "https://astanahub.com/ru/event/past-event",
                    "datetime_start": "2026-11-01T10:00:00+05:00",
                    "datetime_end": "2026-11-02T18:00:00+05:00",
                    "city": "Astana",
                    "event_format": "offline",
                },
            ]
        })
        events = ce.astanahub_events(payload, self.now, astana_only=True)
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]["title"], "AI Engineering Summit Astana")
        self.assertEqual(events[0]["when"], "завтра, 10:00")
        self.assertIn("Astana Hub", events[0]["place"])

    def test_sxodim_items_parses_cards_with_nested_impression_card_divs(self) -> None:
        html_page = """
        <div class="impression-card " data-category="Выставки и ярмарки" data-id="1" data-title="Выставка Ван Гога">
          <div class="impression-card-image">
            <a href="https://sxodim.com/astana/event/van-gogh">img</a>
          </div>
          <div class="impression-card-info">Lumiere Hall, пр. Абая, 8</div>
        </div>
        <div class="impression-card " data-category="Театр" data-id="2" data-title="Пропускаемый спектакль">
          <a href="https://sxodim.com/astana/event/skip-theatre">skip</a>
        </div>
        """
        items = ce.sxodim_items(html_page)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "Выставка Ван Гога")
        self.assertEqual(items[0]["place"], "Lumiere Hall, пр. Абая, 8")
        self.assertEqual(items[0]["url"], "https://sxodim.com/astana/event/van-gogh")

    def test_split_message_respects_telegram_limit(self) -> None:
        text = "\n\n".join(f"<b>Событие {i}</b>\n" + "Описание " * 18 for i in range(25))
        parts = ce.split_message(text, limit=1000)
        self.assertGreater(len(parts), 1)
        for part in parts:
            self.assertLessEqual(len(part), 1000)
            self.assertEqual(part.count("<b>"), part.count("</b>"))

    def test_aqi_label_and_weekend_section_limits(self) -> None:
        self.assertEqual(ce.aqi_label(15), "отличное")
        self.assertEqual(ce.aqi_label(46), "умеренное")
        self.assertEqual(ce.aqi_label(95), "плохое")
        wed = datetime(2026, 12, 2, 10, 0, tzinfo=ce.TZ)
        thu = datetime(2026, 12, 3, 10, 0, tzinfo=ce.TZ)
        fri = datetime(2026, 12, 4, 10, 0, tzinfo=ce.TZ)
        self.assertEqual(ce.section_limit("КИНО", wed), 2)
        self.assertEqual(ce.section_limit("КИНО", thu), 3)
        self.assertEqual(ce.section_limit("ТЕАТР", fri), 4)

    def test_weather_tip_adapts_to_frost_rain_and_comfort(self) -> None:
        self.assertIn("Морозный", ce.weather_tip(-18, 12, 10))
        self.assertIn("зонт", ce.weather_tip(8, 10, 75))
        self.assertIn("прогулка", ce.weather_tip(18, 10, 5))

    def test_block_renders_clickable_escaped_html_and_expandable_quote(self) -> None:
        rendered = "\n".join(
            ce.block(
                "ТЕАТР",
                [{
                    "title": "Ромео & Джульетта <Премьера>",
                    "when": "сегодня, 19:00",
                    "place": "Astana Opera",
                    "about": "Очень подробное описание постановки на сцене Большого зала " * 3,
                    "url": "https://teatr.kz/show?a=1&b=2",
                }],
            )
        )
        self.assertIn("<b>🎭 ТЕАТР</b>", rendered)
        self.assertIn("Ромео &amp; Джульетта &lt;Премьера&gt;", rendered)
        self.assertIn('href="https://teatr.kz/show?a=1&amp;b=2"', rendered)
        self.assertIn("<blockquote expandable>", rendered)


if __name__ == "__main__":
    unittest.main()
