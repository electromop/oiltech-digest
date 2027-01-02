"""Реестр оверрайдов источников: данные, которые применяет source_overrides.apply_overrides.

Отдельно от кода применения: реестр правится часто и по одной записи, а код почти никогда.
"""

from __future__ import annotations

# Ключ: точное имя источника (sources.name). Значения:
#   source_type: опционально, но ОБЯЗАТЕЛЬНО для неуникальных имён: естественный ключ
#     таблицы: пара (name, source_type), одно издание живёт двумя строками (сайт 'Media' +
#     'Telegram'-канал) под общим именем. Без него имя с двумя строками считается
#     неоднозначным и оверрайд НЕ применяется (шумно, см. apply_overrides).
#   parse_strategy: обязательно ('playwright' для JS/WAF-сайтов, 'rss' для лент);
#   listing_url: опционально; None = не трогать (берётся из url/сидера).
#   listing_selector: опционально; CSS/XPath карточек листинга. Нужен, когда на странице
#     НЕСКОЛЬКО блоков ссылок и «чужой» побеждает по очкам (сквозной сайдбар общей ленты
#     у федеральных СМИ). При заданном селекторе кандидаты берутся ТОЛЬКО из него.
#   listing_strategy: опционально; 'page_order' = лента, выбранная селектором, уже идёт
#     от новых к старым, и её порядок не перестраивается по датам (карточка без даты
#     не уходит за лимит). Без listing_selector/article_link_selector не действует.
#   article_link_selector: опционально; CSS ссылок на статьи (внутри карточки, если задан listing_selector).
#     Нужен, когда рядом со статьями на странице меню, фильтры или пагинация.
#   article_date_selector: опционально; CSS даты внутри карточки листинга.
#   rss_url: опционально; для RSS-лент с нестандартным/сменившимся URL фида.
#   url: опционально; для telegram/прочих с исправленным каналом/адресом.
#   network_region: опционально. 'external' = фетчить через зарубежный воркер: для западных
#     сайтов, к которым с РФ-сервера нет доступа, но которые открываются из NL. Действует
#     только при FETCH_EXTERNAL_ENABLED=1, иначе источник парсится локально как обычно.
#     'mac' = страницы приносит программа с Mac администратора (mac_collector.py): для сайтов,
#     которые отказывают сетям хостинга целиком. Ядро и NL такой источник не трогают.
# Сайт JPT (jpt.spe.org, Arc Publishing): карточки ленты .PromoB и .PromoA, ссылка в *-title,
# дата в *-by-line. С 12.11.2026 сайт отказывает сетям обоих серверов (403 при любой подписи),
# с обычного компьютера открывается. Одно место на все записи сайта, ниже только адреса.
_JPT_SITE = {
    "parse_strategy": "request",
    "listing_selector": ".PromoB, .PromoA",
    "article_link_selector": ".PromoB-title a, .PromoA-title a",
    "article_date_selector": ".PromoB-by-line, .PromoA-by-line",
    "network_region": "mac",
}

SOURCE_OVERRIDES: dict[str, dict] = {
    # --- JPT по разделам (13.09) ---------------------------------------------
    # Издание читалось ОДНОЙ страницей /latest-news: 14 карточек, ~5 статей в неделю.
    # Замер 13.09: у JPT 40+ тематических разделов, 11 из них дают 99 уникальных статей,
    # и 66 из них у нас НЕ БЫЛО. Заказчик 24.08: «обратите внимание на источник JPT,
    # для нефтянки это маст хэв, номер 1 в мире, а оттуда мало что подтягивается».
    # Первый прогон восьми разделов принёс 23 статьи: ровно технологические
    # («Autonomous Robot for Gas Detection», «Digital Twin of Completions Operations»,
    # «Quantum Computing Use Cases for the Oil and Gas Industry»).
    # Строки источников заведены в базе разово, реестр их только настраивает: apply_overrides
    # обновляет существующие, а не создаёт.
    # Новых статей разделы дают мало (их раньше забирает основной JPT), но в них попадают статьи журнала, которых
    # в общей ленте уже нет; знакомые адреса второй раз не качаются.
    "JPT — R&D и инновации": {"source_type": "Journal", **_JPT_SITE,
        "listing_url": "https://jpt.spe.org/topic/r-d-innovation"},
    "JPT — Роботизация": {"source_type": "Journal", **_JPT_SITE,
        "listing_url": "https://jpt.spe.org/topic/robotics-unmanned-systems"},
    "JPT — Бурение": {"source_type": "Journal", **_JPT_SITE,
        "listing_url": "https://jpt.spe.org/topic/drilling"},
    "JPT — Заканчивание": {"source_type": "Journal", **_JPT_SITE,
        "listing_url": "https://jpt.spe.org/topic/completions"},
    "JPT — Внутрискважинные работы": {"source_type": "Journal", **_JPT_SITE,
        "listing_url": "https://jpt.spe.org/topic/well-intervention"},
    "JPT — Инспекция и ТОиР": {"source_type": "Journal", **_JPT_SITE,
        "listing_url": "https://jpt.spe.org/topic/inspection-maintenance"},
    "JPT — Промышленная безопасность": {"source_type": "Journal", **_JPT_SITE,
        "listing_url": "https://jpt.spe.org/topic/safety"},
    "JPT — Водоподготовка": {"source_type": "Journal", **_JPT_SITE,
        "listing_url": "https://jpt.spe.org/topic/water-management"},
    # Раздел для молодых инженеров: разборы технологий, которых в общей ленте нет (проба 01.01.2027: 5 статей, 10-18 тыс.
    # знаков).
    # Свой селектор ссылок: рядом на странице блок общей ленты JPT.
    "JPT: The Way Ahead": {"source_type": "Journal", **_JPT_SITE, "listing_url": "https://jpt.spe.org/twa",
        "article_link_selector": '.PromoB-title a[href*="/twa/"], .PromoA-title a[href*="/twa/"]'},

    # Проверено на проде:
    # Ревизия 17.07: без listing_url скребли главную и замолчали с 01.07. Явный newsroom
    # подтверждён рендером: «Shell to sell Sprng Energy group...» 13 Jul 2026.
    "Shell": {"parse_strategy": "playwright",
              "listing_url": "https://www.shell.com/news-and-insights/newsroom/news-and-media-releases.html"},
    # Baker Hughes, 01.01.2027: под честной подписью лента открывается обычным запросом, 9 релизов с датой.
    "Baker Hughes": {"parse_strategy": "request", "network_region": "auto",
                     "listing_url": "https://www.bakerhughes.com/company/news",
                     "article_link_selector": 'a[href*="/company/news/"]'},
    # Endeavor Business Media сменил схему RSS: старый путь /__rss/website-scheduled-content/
    # отдаёт 404, новый формат: query-параметр ?input={"sectionAlias":"home"}. Храним
    # percent-encoded (без сырых {}"" ), чтобы пережить и SQL, и requote_uri в requests.
    # Проверено: ленты живые, со свежими статьями (июнь 2026).
    "Oil & Gas Journal": {"parse_strategy": "rss",
                          "rss_url": "https://www.ogj.com/__rss/website-scheduled-content.xml?input=%7B%22sectionAlias%22%3A%22home%22%7D"},
    "Offshore Magazine": {"parse_strategy": "rss",
                          "rss_url": "https://www.offshore-mag.com/__rss/website-scheduled-content.xml?input=%7B%22sectionAlias%22%3A%22home%22%7D"},
    "Automation World": {"parse_strategy": "rss",
                         "rss_url": "https://www.automationworld.com/__rss/website-scheduled-content.xml?input=%7B%22sectionAlias%22%3A%22home%22%7D"},
    # Отраслевые издания с рабочим RSS (подтверждено живым parse на проде). RSS гео-
    # независим: в отличие от request-newsroom, работает с любого IP одинаково.
    "World Oil": {"parse_strategy": "rss", "rss_url": "https://www.worldoil.com/rss?feed=news"},  # +10
    "Hydrocarbon Processing": {"parse_strategy": "rss", "rss_url": "https://www.hydrocarbonprocessing.com/rss?feed=news"},  # +10 (неполная TLS → verify=False fallback)
    # EIA, 01.01.2027: лента RSS закрыта для программ в robots.txt сайта, а страница Today in Energy открыта: 12 статей с
    # датой, текст 3 тыс. знаков.
    "EIA": {"parse_strategy": "request", "listing_url": "https://www.eia.gov/todayinenergy/",
            "listing_selector": ".tie-article", "article_link_selector": 'h1 a[href*="detail.php?id="]',
            "article_date_selector": ".date"},
    # JS-корпораты, ПОДТВЕРЖДЁННЫЕ на проде (request + listing_url на newsroom отдаёт
    # статьи; анти-заморозка в request_parser держит свежие релизы от застревания):
    # Eni, 28.09: на /media.html рядом с релизами: вечные страницы (media kit, журнал WE,
    # дело OPL 245). Пока у всех было тело чат-бота, их отбивал рубеж «то же тело»; с
    # починкой извлечения (article_page._own_text) они легли бы в ленту. Селектор: только
    # релизы: 5 кандидатов 16-25.09. /media/press-release.html рисуется скриптом (0 релизов).
    "Eni": {"parse_strategy": "request", "listing_url": "https://www.eni.com/en-IT/media.html",
            "article_link_selector": 'a[href*="/media/press-release/20"]'},
    "Petrobras": {"parse_strategy": "request", "listing_url": "https://agencia.petrobras.com.br/en/mais-recentes"},  # +6 на проде
    "IEA": {"parse_strategy": "request", "listing_url": "https://www.iea.org/news"},  # +4 на проде
    # CNOOC, 01.12: без селектора в кандидаты шли и пункты меню («News by Email», отчёты ESG), и они ложились статьями.
    # Ссылки релизов относительные (`./202611/t20261111_123326.html`), селектор по номеру страницы: 8 релизов с датой.
    "CNOOC": {"parse_strategy": "request", "listing_url": "https://www.cnoocltd.com/english/presscenter/pressreleases/2026/",
              "article_link_selector": 'a[href*="/t20"]'},  # годовой путь: обновить в 2027
    # ВАЖНЫЙ УРОК: WebFetch из US-облака видит SSR-версию newsroom, но на NL-проде те же
    # /news часто отдают JS-навигацию (0 статей у request). Поэтому request оставляем
    # ТОЛЬКО для проверенных живым parse на проде. Ниже, playwright-кандидаты: news-URL
    # найден, но listing рендерится через JS → нужен прод-тест с parse_strategy='playwright'
    # (Chromium в образе), как делали с Shell/Baker Hughes. ПОДТВЕРЖДЕНО на проде
    # (playwright рендерит JS и извлекает валидные статьи; пробивает даже 403, на
    # которых падали request/WebFetch, BP/TechnipFMC):
    # SLB, 27.11: лентой был раздел «News & Insights», где релизы вперемешку со страницами людей,
    # продуктов и подборками. Раздел newsroom с селектором отдаёт только релизы и обновления (проба
    # 27.11: 12 кандидатов с датой, свежий 12.11; 10 уже в базе, страницы двух отчётов закрыты защитой, 403).
    "SLB (Schlumberger)": {"parse_strategy": "playwright", "listing_url": "https://www.slb.com/newsroom",
                           "article_link_selector":
                               'a[href*="/newsroom/press-release/"], a[href*="/newsroom/updates/"]'},
    "ADNOC": {"parse_strategy": "playwright", "listing_url": "https://www.adnoc.ae/en/news-and-media"},  # рендер ✓
    # Ревизия 17.07: прежний /socar/en/page/media отдавал 0 статей: только навигацию (тот же
    # паттерн, что у ДРТ/Petronas). Новый URL: 10 статей, даты 22.06-09.07.2026. playwright НЕ
    # нужен: в сыром HTML 10 анкоров <a href="/en/post/...> (проверено голым UA).
    "SOCAR": {"parse_strategy": "request",
              "listing_url": "https://socar.az/en/page/press-releases"},
    "BP": {"parse_strategy": "playwright", "listing_url": "https://www.bp.com/en/global/corporate/news-and-insights/press-releases.html"},  # +3 (был 403 для request)
    "TechnipFMC": {"parse_strategy": "playwright", "listing_url": "https://www.technipfmc.com/en/media/press-releases/"},  # +6 (был 403)
    # Ревизия 17.07: playwright по /about-us/press-release молчал 38 дней. IR-фид живой
    # (10 items, свежак 16.07) и гео-независим. Источник ценнейший: из 18 собранных статей
    # ВСЕ 18 прошли гейт релевантности: 100% полезного сигнала.
    "Halliburton": {"parse_strategy": "rss", "network_region": "auto",
                    "rss_url": "https://ir.halliburton.com/rss/news-releases.xml"},
    # Ссылки релизов ведут в /newsroom/<адрес>. Без селектора статьями становились страницы листания и поиска по дате
    # той же ленты (/news/press-releases?…&page=3, /search/content?f[0]=date:…): 14 «статей» с заголовком «Search».
    # Исключён только переключатель языка (/newsroom/en/?lang=eng): релиз с меткой в адресе остаётся.
    "TotalEnergies": {"parse_strategy": "playwright", "listing_url": "https://totalenergies.com/news/press-releases",
                      "article_link_selector": 'a[href*="/newsroom/"]:not([href*="lang="])'},
    # Ревизия 17.07: /news/ → /news/news-archive/ (хронологическая лента «25 of 1154», SSR,
    # свежак 15.07.2026); прежний URL молчал с 29.06.
    "Aker Solutions": {"parse_strategy": "playwright",
                       "listing_url": "https://www.akersolutions.com/news/news-archive/"},
    "Rystad Energy": {"parse_strategy": "playwright", "listing_url": "https://www.rystadenergy.com/news"},  # рендер ✓ (свежак 08 июня), scheduler собирает в фоне
    # JPT: личная просьба заказчика (24.08: «для нефтянки это маст хэв, номер 1 в мире,
    # а оттуда мало что подтягивается»). Рендер до 12.11 был исправен (219 КБ, ни WAF, ни
    # блокировки): теряли на разборе. Замер по сохранённой странице: без селекторов
    # якорный путь давал 42 кандидата, из них 30: рубрики `/topic/...`, и рубрика же
    # шла ПЕРВОЙ по оценке, занимая слот в выдаче. Дат не было ни у одного.
    # Разметка ленты, Arc Publishing: карточки .PromoB (12 шт.) и .PromoA (2 шт.),
    # ссылка в *-title, дата в *-by-line. Комментарий «даты извлекаются» здесь стоял
    # ошибочно: last_seen_published_at у источника был пуст.
    # 26.11: без браузера, как разделы выше. Адрес с ?page=1 (это первая страница ленты): 26.11
    # один запрос без него получил из кэша CDN копию ленты, застывшую на 11.11, а с ?page=1 лента
    # оба раза пришла свежая.
    "Journal of Petroleum Technology": {**_JPT_SITE,
        "listing_url": "https://jpt.spe.org/latest-news?page=1"},
    # 26.11: лента SPE живёт на сайте JPT и собирается тем же путём. Без селекторов карточек в кандидаты шли рубрики («Fracturing/pressure
    # pumping», «Business/economics»). НЕ ставить listing_url на www.spe.org/en/about/news/:
    # там лента живая, но статьи ведут на jpt.spe.org, а _build_candidate_from_anchor отбрасывает
    # ссылки на чужой хост, и кандидатов 0. RSS у jpt.spe.org мёртвый (0 items, 2021).
    "SPE (Society of Petroleum Engineers)": {**_JPT_SITE,
        "listing_url": "https://jpt.spe.org/topic/spe-news"},
    # НЕ в реестре: listing отдаёт навигацию/SPA-оболочку вместо статей, нужен
    # listing_selector или другой URL (тюнинг отдельной задачей):
    #   Wood Mackenzie #16 (/press-releases/ → blogs/sign-up/topics)
    #   Petroleum Economist #7 (SPA, extract даёт одинаковый текст-оболочку ~31k симв.)
    # network_region='external' (фетч через NL-воркер) НЕ прописываем в реестре: по
    # source-health большинство западных playwright-источников парсятся с РФ (свежие
    # статьи), а live-аудит у них флапает таймаутом. Реальные кандидаты на external
    # помечаются осознанно по id через `set-source-region` и A/B-тестятся (см. CLI).
    # Исключение: сайты, которые отказывают сетям хостинга целиком: их записи несут регион 'mac'
    # (страницы приносит программа с Mac). Исключение держит тест реестра.
    # JS-SPA, ПОДТВЕРЖДЕНЫ playwright-рендером 2026-06-26 (source-dump-listing --render с
    # РФ-core дал реальные ссылки на статьи; request-стратегия давала пустой shell →
    # no_candidates). Гео-доступны с РФ, рендер локальный, роутинг не нужен:
    "OilCapital": {"parse_strategy": "playwright", "listing_url": "https://oilcapital.ru/news"},  # много свежих РФ-нефтегаз новостей (/news/<дата>/<slug>)
    "Узбекнефтегаз": {"parse_strategy": "playwright", "listing_url": "https://www.ung.uz/press"},  # пресс-релизы (/press/page/<id>)
    "Spears & Associates": {"parse_strategy": "playwright", "listing_url": "https://spearsresearch.com/news"},  # drilling research (/news/<slug>)
    # Telegram-каналы с исправленным username (в Excel-сидере были неверные → t.me/s/
    # отдавал пустую ~9.6KB-страницу, posts=0). Правильные проверены на проде (17-20 постов):
    "Газбатюшка": {"parse_strategy": "telegram", "url": "https://t.me/papagaz"},
    "Агентство нефтегазовой информации": {"parse_strategy": "telegram", "url": "https://t.me/oilgasinform"},
    "Новая Энергия": {"parse_strategy": "telegram", "url": "https://t.me/novayaenergiya"},
    "Energy Today": {"parse_strategy": "telegram", "url": "https://t.me/energytodaygroup"},
    # ==== Ревизия источников 2026-07-17 ====
    # Диагностика на проде показала массовую болезнь: у многих источников прописан URL, который
    # НЕ является лентой новостей: карта сайта, страница наград или просто главная. Парсер
    # честно её скребёт, находит навигацию («История дивидендных выплат», «HR Portal»), один раз
    # загребает как «статьи» и дальше получает только дубликаты. Внешне: «источник замолчал».
    # Каждый URL ниже подтверждён живой проверкой + независимой перепроверкой (свежие заголовки
    # 2026 с датами). Оговорка: проверки шли НЕ с РФ-прода → истина = живой parse после деплоя.

    # -- Иностранные: RSS вместо скрейпа (RSS гео-независим и надёжнее) --
    "NOV": {"parse_strategy": "rss", "network_region": "auto",
            "rss_url": "https://investors.nov.com/rss/news-releases.xml"},  # IR-фид, 10 items

    # -- Иностранные: правильный раздел новостей вместо главной/наград --
    # Petronas, 28.09: лента открывается «Featured News»: свежайшим релизом БЕЗ даты, за ним
    # 12 датированных карточек. По общему правилу датированные идут вперёд, и свежайший уходил
    # за лимит 12 («30 Years in Turkmenistan» 25.09). Порядок страницы и есть свежесть:
    # page_order; селектор оставляет только карточки релизов (без меню и отчётов).
    "Petronas": {"parse_strategy": "request",
                 "listing_url": "https://www.petronas.com/media/media-releases",  # был rss.xml = НАГРАДЫ
                 "article_link_selector": 'div[role="article"] a[href*="/media/media-releases/"]',
                 "listing_strategy": "page_order"},
    "Mubadala Energy": {"parse_strategy": "request",
                        "listing_url": "https://mubadalaenergy.com/all-news/",
                        # 18.09: без селектора свежие новости («Learn more»-карточки)
                        # проигрывали по очкам отчётам 2022-2023; с ним 12 кандидатов, 10 с датой.
                        "article_link_selector": 'a[href*="/news/"]'},
    # NB: rss_url НЕ прописывать: /feed/ отдаёт дефолтный WordPress с единственным
    # постом «Hello world!» от 2022; источник замолчал бы навсегда.
    "OPEC": {"parse_strategy": "playwright",
             "listing_url": "https://www.opec.org/press-releases.html"},
    # QatarEnergy, 01.01.2027: сайт отказывает сетям хостинга, с обычного компьютера открыт. Ленту новостей рисует скрипт,
    # а эта страница того же сайта отдаёт 30 новостей с датой сразу; текст новости берётся у службы сайта (page_data.py).
    "QatarEnergy": {"parse_strategy": "request", "network_region": "mac",
                    "listing_url": "https://www.qatarenergy.qa/_layouts/15/11111/en/QatarNews.rss.ashx",
                    "listing_selector": ".latest-news-block-content",
                    "article_link_selector": 'h3 a[href*="newsdetails.aspx?ItemId="]',
                    "article_date_selector": ".dateTxt"},
    "Kuwait Oil Company": {"parse_strategy": "playwright",
                           "listing_url": "https://www.kockw.com/sites/EN/Pages/Media%20Center/News%20And%20Events/Allitems.aspx"},
    # NB: прежний вывод «SharePoint за авторизацией, безнадёжен» ОПРОВЕРГНУТ живым рендером:
    # страница публична (200), в Chrome отдаёт ленту со свежими датами (06/07/2026).

    # -- Правки существующих записей: прописанный URL перестал быть лентой --
    # ==== Ревизия 2026-07-17: РФ-источники ====
    # Все они парсили ГЛАВНУЮ (listing_url не задан → фоллбэк на url), т.е. собирали навигацию.
    "Сургутнефтегаз": {"parse_strategy": "request",
                       "listing_url": "https://www.surgutneftegas.ru/press-center/press_releases/"},
    # Новатэк, 02.12: после релизов на странице ленты идут разделы сайта и фильтры ленты, и сбор положил их статьями
    # («Инвесторам и акционерам», «Раскрытие информации»). Номер релиза в параметре адреса: селектор по нему.
    "Новатэк": {"parse_strategy": "request",
                "listing_url": "https://www.novatek.ru/ru/press/releases/",
                "article_link_selector": 'a[href*="id_4="]'},
    "Сибур": {"parse_strategy": "request",
              "listing_url": "https://www.sibur.ru/ru/press-center/news-and-press/"},
    "Росатом": {"parse_strategy": "request",
                "listing_url": "https://rosatom.ru/press_center/news/"},
    "Ростех": {"parse_strategy": "rss", "rss_url": "https://rostec.ru/rss-yandex/"},  # 50 items, свежие
    "Уфимский государственный нефтяной технический университет": {
        "parse_strategy": "request", "listing_url": "https://rusoil.net/ru/news"},
    "СПбГУ": {"parse_strategy": "rss", "rss_url": "https://spbu.ru/news-events.xml"},
    "МГУ": {"parse_strategy": "playwright", "listing_url": "https://www.msu.ru/news/"},  # сайт: SPA

    # ==== Ревизия 2026-08-22: федеральные СМИ собирали ОБЩУЮ ленту издания ====
    # Та же болезнь, что у РФ-блока выше, но на самых объёмных источниках: профиль издания
    # жил ТОЛЬКО в поле name («Энергетика», «ТЭК»), а на настройку не влиял: у РБК не задан
    # listing_url (фоллбэк на url = главная rbc.ru), у Интерфакса rss_url = общий фид издания.
    # В ленту нефтесервисного дайджеста попадали кот Ларри, приговор экс-генералу Росгвардии
    # и танк «Пантера»: заказчику это видно.
    # `source_type` здесь ОБЯЗАТЕЛЕН: у обоих изданий есть telegram-двойник с ТЕМ ЖЕ именем
    # и до правки apply_overrides (source_overrides.py) оверрайд мог лечь на него (см. её докстринг).
    "Интерфакс ТЭК": {
        "source_type": "Media", "parse_strategy": "request",
        # Проверено живым diagnose_source 22.08: verdict=ok, 8 кандидатов, заголовки
        # отраслевые («Минпромторг хочет к 2030 году довести долю поставляемого оборудования
        # РФ для ТЭК до 90%», «Изменения в топливном демпфере и налоговые послабления в ТЭК»).
        # ⚠️ ФОРМАТ URL: у Интерфакса тег живёт в ПУТИ. Форма `?tag=…` отдаёт 200 и кандидатов,
        # но это ОБЩАЯ лента: замер 22.08: ?tag=ТЭК, ?tag=нефть, ?tag=энергетика вернули ОДИН
        # И ТОТ ЖЕ список (Wildberries, ЦИК, погода в Москве). Неверный URL здесь не падает,
        # а тихо отдаёт мусор: то есть выглядит как успешно применённый оверрайд.
        # 28.09 тег ТЭК → тег «нефть». /tags/ТЭК/: про безопасность объектов ТЭК (удары
        # БПЛА, ЧОПы, теракты), свежее: 01.09; заголовки 22.08 выше: из того же тега.
        # Отраслевой рубрики у interfax.ru нет, из тегов живые и отраслевые: «нефть» (25.09
        # «Цена нефти Brent снизилась…», 23.09 «Саудовская Аравия… увеличила добычу нефти на
        # 14,2%», 14.09 «Нефтедобыча в Казахстане упала на 8,4%»), «Газпром», «СПГ»;
        # «энергетика»: тоже про удары, «нефтедобыча»: 2014 год. Селектор обязателен: без
        # него первым идёт «Все новости», а блок популярного вытесняет выдачу тега.
        "listing_url": "https://www.interfax.ru/tags/%D0%BD%D0%B5%D1%84%D1%82%D1%8C/",
        "listing_selector": ".sPageResult > div",
        "article_link_selector": "h3 a"},
    # NB: rss_url Интерфакса остаётся общей лентой издания. При parse_strategy='request' он не
    # читается (диспетчер в rss_parser.parse_all жёстко по parse_strategy), но возврат стратегии
    # на 'rss': хоть руками, хоть discover-rss: вернёт мусор. Профильного фида у тега нет.
    "РБК Энергетика": {
        "source_type": "Media", "parse_strategy": "playwright",
        # Замер на проде 24.08 (rbc.ru закрыт для не-РФ IP, поэтому проверка шла на сервере).
        # Выдача тега рисуется на JS: request отдаёт 226 КБ / 266 анкеров, playwright на том
        # же URL: 377 КБ / 376 анкеров, и только во втором появляется блок
        # `div.search-item__wrap` с нефтегазовыми заголовками (Brent, Shell покупает ARC
        # Resources, налог на сверхприбыль энергокомпаний, Saudi Aramco).
        # listing_selector ОБЯЗАТЕЛЕН, и это не косметика: на отрендеренной странице ДВА
        # блока ссылок: выдача тега и сквозной сайдбар общей ленты `div.js-news-feed-list`
        # (Марадона, теннисист, Львова-Белова). Без селектора кандидаты берутся из обоих, и
        # сайдбар выигрывает по очкам: замер дал 8 кандидатов из сайдбара и НОЛЬ из тега:
        # то есть источник выглядел бы починенным, а тащил бы ровно тот же мусор.
        # Известное ограничение: тег пополняется медленно: на 24.08 свежайшая статья от
        # 04.08, дальше вглубь до 2021. Мало, но профильно; объём тюнить отдельно.
        "listing_url": "https://www.rbc.ru/tags/?tag=%D0%BD%D0%B5%D1%84%D1%82%D1%8C+%D0%B8+%D0%B3%D0%B0%D0%B7",
        "listing_selector": ".search-item__wrap"},

    # -- Гос-агентства: сайты таймаутят с прода (20с×3), но у них есть официальные telegram-каналы --
    # Telegram с РФ-сервера работает С ПЕРЕБОЯМИ (в логах бывает Network is unreachable), но
    # 7 telegram-источников живы и свежие: канал надёжнее, чем таймаутящий сайт.
    "Минпромторг РФ": {"parse_strategy": "telegram", "url": "https://t.me/minpromtorg_ru"},
    "Росстандарт": {"parse_strategy": "telegram", "url": "https://t.me/rosstandart"},
    "АЦ ТЭК": {"parse_strategy": "telegram", "url": "https://t.me/actekactek"},

    # Группа 🟡 (Playwright рендерит, нужен правильный news-URL), добавляем после проверки:
    # "BCG Energy": {"parse_strategy": "playwright", "listing_url": "..."},

    # ==== Обход 30 молчащих источников, 18.09 ====
    # Эти источники не «перестали работать», они не работали никогда: у ЦДУ ТЭК все 16
    # «статей»: декабрь 2024 и дубли, у Сургутнефтегаза: «Банковские реквизиты». Каждая
    # настройка ниже проверена НОВЫМ кодом парсера на живой ленте с РФ-прода.
    "Томский политехнический университет": {
        # Новости живут на поддомене news.tpu.ru, а источник смотрел на tpu.ru: ссылки на
        # поддомен парсер отсекал как чужой хост. Проверка: 12 кандидатов, все с датой.
        "parse_strategy": "request", "listing_url": "https://news.tpu.ru/news/"},
    "Сколтех": {"parse_strategy": "request", "listing_url": "https://skoltech.ru/news",
                "article_link_selector": 'a[href*="/news/"]'},  # 12 кандидатов, статья 5 тыс. знаков
    "Белоруснефть": {
        # Плитки li.list-entry, ссылка /ru/detail-pages/event/… БЕЗ текста: без селектора их
        # резал фильтр мусора по слову event. curl не проходит устаревший TLS, парсер проходит.
        "parse_strategy": "request", "listing_url": "https://www.belorusneft.by/ru/mediacenter/news/",
        "article_link_selector": 'li.list-entry a[href*="/detail-pages/"]'},
    "ТеДо": {"parse_strategy": "playwright", "listing_url": "https://tedo.ru/press-center",
             "article_link_selector": 'a[href*="/press-center/news-"]'},  # 12 с датой, статья 9 тыс. знаков
    "Б1": {
        # Отдельного списка нет (/analytics/ = 404): карточки обзоров: на главной.
        "parse_strategy": "request", "listing_url": "https://b1.ru",
        "article_link_selector": 'a[href*="/analytics/"]'},
    "Яков и Партнёры": {
        # Самый профильный («Рынок нефтесервиса до 8,4 трлн к 2035»), но дат на сайте нет вовсе.
        "parse_strategy": "request",
        "listing_url": "https://yakovpartners.ru/publications/?industiry=energy-oil-gas",
        "article_link_selector": 'a[href*="/publications/"]:not([href*="industiry"])'},
    "CNOOC / 中国海油": {
        # Браузер парсера с РФ проходит JS-заглушку (curl, нет): 10 кандидатов с датой.
        # Маршрут, auto, а не external: ставится `set-source-region`, не здесь.
        "parse_strategy": "playwright", "listing_url": "https://www.cnooc.com.cn/zxzx/gsxw/"},
    # ==== Закрытые сайты, 01.01.2027 ====
    # Часть сайтов отказывала не адресу сервера, а подписи «под Chrome» (http_client.USER_AGENT). Под честным именем они
    # открылись с ядра. Каждая настройка ниже проверена пробой сбора на живой ленте. Регион у них явный: часть раньше шла через
    # NL.
    "Weatherford": {
        # Дата в соседней ячейке строки таблицы, на странице релиза её нет.
        "parse_strategy": "request", "network_region": "auto",
        "listing_url": "https://www.weatherford.com/investor-relations/investor-news-and-events/news/",
        "listing_selector": "tr", "article_link_selector": 'a[href*="news-article/?ItemID="]',
        "article_date_selector": ".event-date"},
    "Subsea7": {"parse_strategy": "request", "network_region": "auto",
                "listing_url": "https://www.subsea7.com/en/media/company-news.html",
                "article_link_selector": 'a[href*="/company-news/20"]'},
    # Saudi Aramco: без скрипта на странице видна одна, самая свежая новость. Лента обходится много раз в сутки, поэтому
    # каждая новая попадает в сбор, пока стоит первой.
    "Saudi Aramco": {"parse_strategy": "request", "network_region": "auto",
                     "listing_url": "https://www.aramco.com/en/news-media/news",
                     "article_link_selector": 'a[href*="/news-media/news/20"]'},
    # Hart Energy: лента издания отдаёт 100 статей с анонсом на 4-6 тыс. знаков.
    "Hart Energy": {"parse_strategy": "rss", "network_region": "auto",
                    "rss_url": "https://www.hartenergy.com/arc/outboundfeeds/rss/?outputType=xml"},
    "IOGP Safety": {"source_type": "RSS", "parse_strategy": "rss", "network_region": "auto", "rss_url": "https://www.iogp.org/feed/"},
    "BCG Energy": {"parse_strategy": "request", "network_region": "auto",
                   "listing_url": "https://www.bcg.com/industries/energy/insights",
                   "article_link_selector": 'a[href*="/publications/20"]'},
    "Сколково Energy": {"source_type": "Analytics", "parse_strategy": "request", "network_region": "auto",
                        "listing_url": "https://www.skolkovo.ru/centres/senec/senec-research/",
                        "article_link_selector": 'a[href*="/researches/"]'},
    # Сайт аналитики S&P закрыт и под честным именем, а пресс-центр открыт: раздел энергетики, 1-3 релиза в месяц.
    "S&P Global Commodity Insights": {
        "parse_strategy": "request", "network_region": "auto", "url": "https://www.spglobal.com/energy",
        "listing_url": "https://press.spglobal.com/index.php?s=2429&category=785",
        "article_link_selector": 'a[href*="press.spglobal.com/20"]'},
    # Сайты CNPC и PetroChina отвечают 412 любой программе. Новости обеих компаний выходят на портале газеты CNPC:
    # наука и технологии, техника и инжиниринг, разведка и добыча. Дата в адресе статьи.
    "CNPC": {"source_type": "Company / NOC", "parse_strategy": "request", "network_region": "auto",
             "listing_url": "https://news.cnpc.com.cn/kj/",
             "listing_selector": "li", "article_link_selector": 'a[href*="/system/20"]'},
    "CNPC / 中国石油": {"source_type": "RSS", "parse_strategy": "request", "network_region": "auto",
                     "listing_url": "https://news.cnpc.com.cn/cnpcnews/wzgc/",
                     "listing_selector": "li", "article_link_selector": 'a[href*="/system/20"]'},
    "PetroChina / 中国石油股份": {"parse_strategy": "request", "network_region": "auto",
                             "listing_url": "https://news.cnpc.com.cn/cnpcnews/ktkf/",
                             "listing_selector": "li", "article_link_selector": 'a[href*="/system/20"]'},
    # Общий сайт TotalEnergies браузеру открывается через раз (запись выше), американский открыт всегда: сделки группы в США.
    "TotalEnergies USA": {"parse_strategy": "request",
                          "listing_url": "https://corporate.totalenergies.us/news",
                          "article_link_selector": 'a[href*="/news/"]'},
    # Сайт Neftegaz.ru закрыт проверкой на скриптах, а журнал издания открыт: технические статьи на 4-20 тыс. знаков. Дат в
    # разделе нет (они на странице статьи), порядок страницы и есть свежесть.
    "Neftegaz.RU, журнал: нефтесервис": {
        "parse_strategy": "request", "listing_url": "https://magazine.neftegaz.ru/articles/nefteservis/",
        "article_link_selector": 'a[href*="/articles/nefteservis/"]', "listing_strategy": "page_order"},
    "Neftegaz.RU, журнал: бурение": {
        "parse_strategy": "request", "listing_url": "https://magazine.neftegaz.ru/articles/burenie/",
        "article_link_selector": 'a[href*="/articles/burenie/"]', "listing_strategy": "page_order"},
    # Deloitte отказывает сетям хостинга, с обычного компьютера открыт: обзоры по нефти и газу в центре энергетики.
    "Deloitte Energy, Resources & Industrials": {
        "parse_strategy": "request", "network_region": "mac",
        "listing_url": "https://www.deloitte.com/us/en/insights/research-centers/center-energy-industrials.html",
        "article_link_selector": 'a[href*="/insights/industry/oil-and-gas/"], '
                                 'a[href*="/insights/industry/energy-resources-industrials/"]'},

    # ==== Хвосты молчащих источников, 28.09 ====
    "Southwest Petroleum University": {
        # SWPU (id 23065, из админки) смотрел на главную /en/: меню («Achievements Release»)
        # и анонсы лекций. С починкой извлечения (форма без полей ввода) они легли бы в ленту
        # новостями. Лента новостей: /en/index/NEWS.htm: 15 кандидатов, все с датой.
        "parse_strategy": "request", "listing_url": "https://www.swpu.edu.cn/en/index/NEWS.htm"},
    # НЕ в реестре, 28.09: настройкой не лечатся, решение за владельцем:
    #   «Центр энергетики Московской школы управления СКОЛКОВО» (двойник «Сколково Energy»):
    #   energy.skolkovo.ru переадресует любой адрес на главную бизнес-школы (мусор закрывает
    #   request_parser._moved_to_home_page) → архив.
    #   ONGC: ongcindia.com не отвечает ни из РФ, ни из KZ и US → проба через NL, иначе архив.

    # ==== Битые ленты, 26.11 ====
    # Сбор у них шёл без ошибок и молчал: лента отвечала, но не тем. Каждая настройка ниже проверена
    # пробой сбора на живой ленте с РФ-прода 26.11.
    # Три журнала одного издателя: при редизайне 12.10 RSS убран, адрес ленты отдаёт 404, ссылки на
    # ленту на главной нет. Листинг /news/ отдаёт 12 последних новостей, дата в адресе (/26112026/
    # читается как 26.11.2026), текст со страницы 0,5-8 тыс. знаков: короткие тексты и на сайте
    # помечены «1 min read».
    "LNG Industry": {"parse_strategy": "request",
                     "listing_url": "https://www.lngindustry.com/news/"},
    "Oilfield Technology": {"parse_strategy": "request",
                            "listing_url": "https://www.oilfieldtechnology.com/news/"},
    "World Pipelines": {"parse_strategy": "request",
                        "listing_url": "https://www.worldpipelines.com/news/"},
    # КазМунайГаз: RSS пресс-релизов с 23.10 отдаёт код 200 с ошибкой PHP вместо записей
    # (0 пунктов). Листинг пресс-релизов: 10 релизов (у 9 дата), текст 1-3 тыс. знаков. Без
    # :not([href*="?"]) селектор цепляет фильтр по годам и пагинацию.
    "КазМунайГаз": {"parse_strategy": "request",
                    "listing_url": "https://www.kmg.kz/ru/press-center/press-releases/",
                    "article_link_selector":
                        'a[href*="/press-center/press-releases/"]:not([href*="?"])'},
    # Минобрнауки: с 18.09 по адресу RSS отдаётся служебная HTML-страница (0 пунктов). Листинг
    # новостей с селектором заголовков: 9 новостей, текст 1,7-5,5 тыс. знаков. Без селектора
    # кандидатами шли разделы («Новости Министерства», «Экспертный совет»): они и легли в базу
    # статьями в сентябре. Даты у новостей нет: в карточке «26 ноября» без года, такую форму разбор
    # дат не читает, в ленте стоит дата сбора.
    "Минобрнауки РФ": {"parse_strategy": "request",
                       "listing_url": "https://minobrnauki.gov.ru/press-center/news/",
                       "article_link_selector": "h4.news-item-title a"},
    # АНГИ, сайт: источник читал главную без селектора. На ней три блока ссылок на новости:
    # основная лента, колонка аналитики и «выбор редакции». Без дат кандидаты шли по очкам, в лимит
    # 12 попадали материалы колонок, а свежие новости ленты уходили за лимит: за 14 дней до 26.11
    # сайт выдал 367 номеров новостей, собрано 123. Селектор оставляет основную ленту, её порядок
    # на странице и есть свежесть. Адрес с http, как у собранных новостей (проба шла по нему). RSS
    # сайта не годится: в нём анонс около 280 знаков, а добор текста оставил бы короткие новости
    # анонсом.
    "Агентство нефтегазовой информации (сайт)": {
        "parse_strategy": "request", "listing_url": "http://www.angi.ru/",
        "listing_selector": "article.oneNews div.newslink",
        "article_link_selector": 'a[href*="/news/"]',
        "listing_strategy": "page_order"},

    # ==== Проход источников, 27.11 ====
    # Лентой стояла главная сайта, и сбор брал меню («Natural Gas Segment», «Social Responsibility»).
    # Пресс-релизы рисуются скриптом: обычный запрос видит только меню, браузер 5 релизов с датой
    # (свежий 04.11).
    "Jereh Group / 杰瑞集团": {"parse_strategy": "playwright",
                             "listing_url": "https://www.jereh.com/en/news/press-release",
                             "article_link_selector": 'a[href*="/news/news-detail-"]'},
    # Лентой стояла главная журнала InTech, а журнал переехал на automation.com (он у нас есть отдельным
    # источником). Лента пресс-релизов ISA: 12 релизов с датой, текст 3-4 тыс. знаков.
    "ISA / InTech": {"parse_strategy": "request", "listing_url": "https://www.isa.org/news-press-releases"},
    # Новости сайта Welltec: карточки ленты рисует скрипт, браузером 12 новостей; дат в карточках нет, они в данных
    # страницы (атрибут data-content, поля Link и Date). Без дат сбор открывал бы старые новости в каждом цикле.
    "Welltec": {"parse_strategy": "playwright", "listing_url": "https://www.welltec.com/discover/news",
                "article_link_selector": 'a[href*="/discover/news/"]'},
    # iFactory, 01.12: лентой стояла главная, и сбор брал страницы продуктов. Новостей у сайта нет, статьи вендора в
    # разделе /article/ (около 6 в день, отраслевые руководства по обслуживанию заводов и ИИ): у каждой карточки дата,
    # ссылки относительные, без селектора 12 последних статей.
    "iFactory (промышленный AI)": {"parse_strategy": "request", "listing_url": "https://ifactoryapp.com/article/"},
    # Anton Oilfield Services, 02.12: лентой стояла главная сайта, и сбор брал страницы меню и объявления для биржи
    # 2021-2022 годов. Новости компании в разделе Corporate News: таблица «дата, заголовок» от новых к старым, дата
    # годом вперёд из двух цифр («26-09-09»), 1-3 новости в год. На странице новости даты нет: она берётся из ленты.
    "Anton Oilfield Services / 安东石油": {
        "parse_strategy": "request",
        "listing_url": "https://en.antonoil.com/index.php?m=content&c=index&a=lists&catid=82",
        "listing_selector": "tr.results-row", "article_link_selector": 'a[href*="a=show"]',
        "article_date_selector": "td:first-child", "listing_strategy": "page_order"},
}
