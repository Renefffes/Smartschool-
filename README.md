# Smartschool MCP 1.1

Verbind Claude, ChatGPT en andere AI-apps met **alles** in Smartschool: berichten lezen én sturen, medeleerlingen en leerkrachten, vakken, documenten, punten, planner, agenda, Mijn documenten en Intradesk.

Gebaseerd op [MauroDruwel/smartschool-mcp](https://github.com/MauroDruwel/smartschool-mcp) (MIT). Alle 21 originele tools blijven; versie 1.0 bracht er 69 bij en versie 1.1 nog eens **133** (223 in totaal), plus 3 nieuwe prompts. Te veel tools voor ChatGPT? Zet `MCP_TOOLSET=light` (±30 kerntools).

## Wat is er nieuw in 1.0

| Probleem in de basisversie | Oplossing |
|---|---|
| Bijna elke dag opnieuw verbinden | Logins zitten nu versleuteld (AES-256-GCM) in het token zelf. De server bewaart niets in het geheugen, dus een herstart van Vercel logt je niet meer uit. Toegang 30 dagen, automatisch vernieuwd tot 365 dagen. |
| Downloads belandden op de schijf van Vercel | Elk bestand komt rechtstreeks bij de AI: tekst uit PDF/Word/PowerPoint/Excel/OpenDocument, afbeeldingen als beeld, kleine bestanden als bijlage, plus een downloadlink die 1 uur werkt. |
| Kapotte code (`auth.py`, `server.py` hadden syntaxfouten) | Opgelost en getest. |
| Saai Engelstalig inlogscherm | Nieuw Nederlandstalig scherm met Smartschool-logo, toon-wachtwoord, school onthouden, laadindicator. Typ gewoon `mijnschool`. |
| Trage verbinding | Sessies worden 6 uur hergebruikt, de controle-request gebeurt hoogstens elke 15 minuten, en de login van het inlogscherm wordt meteen hergebruikt. |
| Geen logo | Smartschool-logo als MCP-icoon, favicon en op alle pagina's. |

## Nieuw in 1.1: 133 slimme tools

Samengestelde tools bovenop dezelfde Smartschool-gegevens als 1.0 (geen nieuwe of geraden Smartschool-adressen). Tools die iets wijzigen staan standaard op `dry_run=true`; `draft_*`-tools versturen **nooit** iets.

**Dag, week & rooster**

- `get_tomorrow_overview` — volgende schooldag: lessen, toetsen, taken, activiteiten
- `get_day_overview` — alles op één dag (datum of offset)
- `get_bag_checklist` — boekentas-checklist voor morgen, met toetsen/taken
- `get_next_school_day` — volgende dag met les en begin-/einduur
- `get_free_periods` — tussenuren op een dag
- `get_schedule_changes` — vermoedelijke roosterwijzigingen t.o.v. vorige week
- `get_school_day_times` — begin- en einduur per dag van een week
- `get_week_overview` — compacte week: lessen, toetsen, taken per dag
- `compare_weeks` — twee weken vergelijken (lessen per vak, toetsen)
- `compare_days` — twee dagen vergelijken
- `get_lessons_per_course` — aantal lessen en minuten per vak in een week
- `get_course_schedule` — wanneer een vak de komende dagen op het rooster staat
- `get_next_lesson_of_course` — volgende les van één vak, met aftelling
- `get_teacher_schedule` — je lessen bij één leerkracht
- `get_rooms_overview` — in welke lokalen je deze week zit
- `find_free_slots` — vrije momenten (geen les/activiteit) om te studeren
- `get_next_holiday` — volgende vakantie/vrije dag en hoeveel (school)dagen nog
- `get_school_days_left` — schooldagen tot het einde van het schooljaar
- `get_past_week_review` — terugblik op vorige week
- `get_weekend_tasks` — wat er maandag/dinsdag moet: weekendwerk
- `get_exam_schedule` — examenrooster: alle toetsen per dag
- `get_planner_statistics` — plannerstatistiek per type en vak
- `get_planner_attachments` — planner-items met bijlagen (ids om te downloaden)
- `get_planner_links` — alle links (Bookwidgets, sites) uit de planner
- `get_unconfirmed_items` — items onder voorbehoud
- `get_pinned_items` — vastgepinde planner-items
- `count_lessons_until` — hoeveel lessen van een vak nog tot een datum

**Taken & toetsen**

- `get_homework_by_course` — taken per vak
- `get_tests_by_course` — toetsen per vak
- `get_test_material` — leerstof van komende toetsen (beschrijving, bijlagen, links)
- `get_past_deadlines` — deadlines die net verstreken zijn
- `get_deadline_countdown` — aftelling voor elke toets en taak
- `get_next_test` — de eerstvolgende toets
- `get_next_deadline` — de eerstvolgende taakdeadline
- `get_busy_days` — drukste dagen (toetsen×3 + taken)
- `get_workload_per_week` — werkdruk per week
- `estimate_study_time` — geschatte studietijd per toets/taak
- `get_test_count_per_course` — aantal toetsen per vak (voorbij en komend)
- `get_tests_in_week` — toetsen van een bepaalde week
- `get_tasks_in_week` — taken van een bepaalde week
- `get_quiet_days` — schooldagen zonder toetsen of deadlines
- `plan_homework_sessions` — huiswerk verdelen over de avonden
- `get_test_conflicts` — dagen met twee of meer toetsen
- `get_study_priorities` — welke toets eerst: snel + zwak vak
- `get_tests_with_lessons_left` — hoeveel lessen nog vóór elke toets

**Punten**

- `get_grade_trend` — puntentrend per vak (stijgend/dalend)
- `simulate_grade` — wat-als: gemiddelde na extra punten
- `get_focus_courses` — vakken die aandacht nodig hebben
- `get_best_results` — beste punten
- `get_worst_results` — zwakste punten
- `get_grade_distribution` — verdeling van je punten per %-schijf
- `compare_periods` — twee periodes vergelijken per vak
- `get_course_grade_report` — volledig puntenrapport van één vak
- `get_results_by_teacher` — punten per leerkracht
- `get_results_in_range` — punten tussen twee datums
- `get_text_results` — evaluaties zonder cijfer
- `get_non_counting_results` — punten die niet meetellen
- `get_results_with_feedback` — punten met feedback van de leerkracht
- `get_pass_streak` — reeks voldoendes
- `calculate_target_overall` — nodige score voor een totaaldoel
- `get_class_average_gaps` — verschil met het klasgemiddelde (parallel opgehaald)
- `get_monthly_averages` — gemiddelde per maand
- `get_report_card_preview` — rapport-preview per vak en periode
- `convert_score` — score omrekenen (%, /10, /20)
- `get_result_count_per_course` — aantal punten per vak
- `get_latest_result_per_course` — laatste punt per vak
- `get_grade_change_since` — hoe gemiddelden veranderden in N dagen
- `simulate_drop_lowest` — gemiddelde zonder je laagste punt
- `get_points_lost_per_course` — waar je de meeste punten verloor
- `get_component_averages` — gemiddelde per component (dagelijks werk, toetsen)
- `get_current_period_results` — punten van de huidige periode

**Berichten**

- `get_unanswered_messages` — berichten die je nog niet beantwoordde
- `get_messages_from_teacher` — berichten van één persoon
- `get_teacher_messages` — berichten van je leerkrachten
- `get_message_thread` — gesprek met hetzelfde onderwerp (inbox + verzonden)
- `search_attachments` — bijlagen zoeken op bestandsnaam
- `list_recent_attachments` — alle recente bijlagen
- `get_flagged_messages` — gemarkeerde berichten (vlag)
- `get_messages_in_range` — berichten tussen twee datums
- `get_sent_messages_summary` — wat je verstuurde
- `get_messaging_statistics` — berichtstatistiek per maand en afzender
- `get_message_digest` — tekst van recente berichten om samen te vatten
- `extract_message_dates` — datums/deadlines uit berichten halen
- `get_messages_with_attachments` — berichten met bijlagen
- `get_oldest_unread` — oudste ongelezen berichten
- `get_mailbox_counts` — aantal berichten per map
- `get_message_senders` — wie je berichten stuurde
- `get_messages_today` — berichten van vandaag
- `draft_message` — concept maken (verstuurt nooit)
- `draft_reply` — antwoordconcept (verstuurt nooit)
- `draft_message_to_teacher` — concept naar de leerkracht van een vak (verstuurt nooit)
- `mark_all_read_from` — alles van één afzender gelezen markeren (schrijft; dry_run standaard)
- `archive_old_messages` — oude berichten archiveren (schrijft; dry_run standaard)
- `flag_messages_from` — berichten van een afzender markeren (schrijft; dry_run standaard)

**Documenten & studiemateriaal**

- `get_document_tree` — volledige documentenboom van een vak
- `get_document_stats` — documentstatistiek per vak
- `find_documents_by_type` — documenten van één type (pdf, pptx…)
- `get_largest_documents` — grootste bestanden
- `get_course_links` — alle weblinks in vakdocumenten
- `get_new_documents_by_course` — nieuwe documenten per vak
- `get_document_outline` — inhoudstafel/koppen van een document
- `make_flashcards` — flashcards uit een document
- `make_practice_test` — invuloefeningen uit een document
- `get_document_keywords` — kernwoorden van een document
- `search_in_document` — zoeken in de tekst van een document
- `estimate_reading_time` — lees- en studietijd van een document
- `get_document_summary_material` — materiaal voor een samenvatting
- `get_documents_for_test` — documenten die bij een toets horen
- `search_my_documents` — zoeken in Mijn documenten
- `get_my_documents_tree` — boom van Mijn documenten
- `get_my_documents_stats` — statistiek van Mijn documenten
- `search_intradesk` — zoeken in Intradesk
- `make_flashcards_from_text` — flashcards uit eender welke tekst
- `make_practice_test_from_text` — invuloefeningen uit eender welke tekst
- `summarize_text_structure` — structuur, kernzinnen en kernwoorden van een tekst

**Afwezigheden, LVS & rapporten**

- `get_recent_absences` — recente afwezigheden
- `get_absences_by_code` — afwezigheden per code/reden
- `get_missed_lessons` — lessen gemist door afwezigheid
- `get_missed_tests` — toetsen op dagen dat je afwezig was
- `get_notes_by_category` — LVS-notities per categorie
- `get_unviewed_notes` — LVS-notities die je nog niet bekeek
- `get_current_period` — huidige periode en klas
- `get_latest_report` — nieuwste rapport
- `get_school_year_progress` — hoe ver het schooljaar is

**Overzichten**

- `get_teacher_overview` — alles over één leerkracht
- `get_weekly_report` — weekrapport
- `get_dashboard` — mini-dashboard
- `get_evening_check` — avondcheck voor morgen
- `get_what_changed_since` — wat er nieuw is sinds N dagen
- `get_course_dashboard` — één vak op één scherm

**Systeem**

- `clear_cache` — cache wissen (verse gegevens)
- `get_cache_status` — cache-instellingen en gebruik
- `get_toolset_info` — actieve toolset (all/light) en aantal tools

## Snelheid (1.1)

- **Cache per gebruiker** (`MCP_CACHE_TTL`, standaard 300 s): vakkenlijst, rooster per week, planner, punten, documentenbomen, adresboek-zoekopdrachten, berichtkoppen (60 s), Mijn documenten, Intradesk, periodes, rapporten, LVS. Begrensd (`MCP_CACHE_MAX_ENTRIES`, standaard 300 items; documenttekst apart, max. 24 teksten van 25 000 tekens) en nooit ruwe bestanden. Schrijf-tools wissen de betrokken cache meteen; `clear_cache` wist alles van jouw account.
- **Parallel ophalen** met een kleine threadpool (`MCP_WORKERS`, max. 4): documenten van alle vakken, roosterweken, klasgemiddelden, bijlagenlijsten, berichten.
- **Eén sessie per tool-oproep**: samengestelde tools loggen één keer in/controleren één keer en hergebruiken die sessie voor alle gegevens.
- **Compacte antwoorden**: JSON zonder inspringing en zonder lege/`null`-velden (`MCP_COMPACT_JSON=0` om uit te zetten); de nieuwe tools sturen hun antwoord maar één keer (geen dubbele `structuredContent`) en kappen lange lijsten af.
- **gzip** voor HTTP-antwoorden vanaf 1 KB (`MCP_GZIP=0` om uit te zetten); event-streams worden nooit gecomprimeerd.
- **Minder tools = snellere ChatGPT**: `MCP_TOOLSET=light` toont enkel ±30 kerntools, `MCP_TOOLSET=all` (standaard) alles. Een kommalijst met toolnamen mag ook.
- Zware bibliotheken (pypdf, …) worden pas geladen als ze nodig zijn.

### Gratis op Render (0,1 vCPU, 512 MB)

- **Start Command**: `uvicorn app:app --host 0.0.0.0 --port $PORT --workers 1` (één worker: de cache en sessies leven in dat ene proces, en zo blijft het geheugen laag; gemeten ±80 MB na opstarten met alle tools).
- **Wakker houden**: een gratis Render-service slaapt na 15 minuten zonder verkeer en de eerste oproep duurt dan ±30-60 s. Laat een gratis pinger (bv. [UptimeRobot](https://uptimerobot.com) of [cron-job.org](https://cron-job.org)) elke **10 minuten** `https://<jouw-service>.onrender.com/health` openen (HTTP(S)-monitor, methode GET). `/health` raakt Smartschool niet aan en logt niemand in. Let op: Render geeft gratis services 750 uur per maand; één service die altijd wakker is past daar net in.

## Gratis hosten op Vercel (kan volledig op een Chromebook)

1. **Pak de zip uit** (Bestanden-app → dubbelklik op de zip → kopieer de map).
2. **GitHub**: maak een gratis account op github.com → *New repository* (bv. `smartschool-mcp`, Private mag) → *uploading an existing file* → sleep **de inhoud** van de map erin (dus `app.py`, `smartschool_mcp/`, … bovenaan, niet de map zelf) → *Commit changes*.
3. **Vercel**: ga naar vercel.com → *Sign up* met je GitHub-account (Hobby = gratis) → *Add New… → Project* → kies je repo → *Import*.
4. Open **Environment Variables** en voeg toe:
   - `MCP_SECRET_KEY` = een lange willekeurige tekst van minstens 40 tekens (bv. uit een wachtwoordgenerator). **Verander deze nooit meer**, anders moet iedereen opnieuw inloggen.
5. Klik **Deploy**. Na ± 1 minuut krijg je een adres zoals `https://smartschool-mcp-jouwnaam.vercel.app`.
6. Open dat adres: je ziet het Smartschool-logo en "✔ Klaar voor gebruik".
7. **Verbinden in Claude**: Instellingen → Connectors → *Add custom connector* → URL: `https://<jouw-adres>.vercel.app/mcp` → *Connect* → log in op het Smartschool-scherm. Klaar.
   ChatGPT (Developer mode → Connectors) en andere apps werken met dezelfde URL.

Tips:
- Vraagt Vercel zelf om in te loggen als je de pagina opent? Zet dan *Settings → Deployment Protection → Vercel Authentication* uit.
- Wil je een eigen domein? Zet dan ook `MCP_ISSUER_URL=https://jouw-domein` als variabele.
- Updates: upload de nieuwe bestanden naar GitHub; Vercel deployt automatisch. Je blijft ingelogd.

## Alle tools uit 1.0

**Berichten** — `get_messages`, `get_message`, `send_message`, `send_message_to_class`, `reply_to_message`, `reply_all_to_message`, `forward_message`, `mark_messages_read`, `mark_message_unread`, `set_message_flag`, `archive_messages`, `delete_message`, `get_unread_count`, `search_all_messages`, `get_inbox_summary`, `get_attachments`, `download_attachment`, `read_all_message_attachments`

**Mensen** — `search_people`, `search_groups`, `get_classmates`, `get_my_profile`, `get_my_teachers`, `find_teacher`, `get_children`, `switch_child`

**Vakken & documenten** — `get_courses`, `list_all_courses_with_ids`, `get_course_overview`, `get_course_documents`, `download_course_document`, `read_course_document`, `read_course_folder`, `search_documents`, `get_recent_documents`, `get_learning_paths`, `get_learning_path`, `get_learning_path_progress`

**Punten & rapporten** — `get_results`, `get_course_averages`, `get_grade_statistics`, `get_results_by_period`, `get_new_results`, `get_result_details`, `calculate_needed_score`, `get_failing_results`, `compare_with_class_average`, `get_reports`, `list_reports_with_ids`, `download_report`, `get_periods`

**Planner & agenda** — `get_schedule`, `get_week_schedule`, `get_schedule_range`, `get_next_lesson`, `get_lesson_details`, `get_lesson_hours`, `get_future_tasks`, `get_planned_elements`, `get_planned_element_details`, `download_planned_attachment`, `get_upcoming_tests`, `get_homework`, `get_free_days`, `get_school_events`, `search_planner`, `get_today_overview`, `get_deadline_radar`, `make_study_plan`, `export_calendar_ics`

**Mijn documenten** — `list_my_documents`, `download_my_document`, `upload_to_my_documents`, `create_my_documents_folder`, `rename_my_document`, `move_my_document`, `trash_my_document`, `set_my_document_favourite`

**Intradesk** — `list_intradesk`, `download_intradesk_file`

**Leerlingvolgsysteem & homepage** — `get_student_notes`, `get_student_absences`, `get_absence_statistics`, `get_student_support_links`, `get_homepage_blocks`, `download_homepage_image`

**Overig** — `search_everything`, `read_file_link`, `check_connection`, `get_school_info`

**Nieuw in 1.1** — zie de lijst hierboven.

**Toolset `light`** — `get_dashboard`, `get_today_overview`, `get_tomorrow_overview`, `get_schedule`, `get_week_schedule`, `get_week_overview`, `get_bag_checklist`, `get_upcoming_tests`, `get_homework`, `get_test_material`, `get_planned_element_details`, `download_planned_attachment`, `get_results`, `get_course_averages`, `get_new_results`, `get_grade_trend`, `simulate_grade`, `get_messages`, `get_message`, `get_unread_count`, `draft_message`, `send_message`, `reply_to_message`, `download_attachment`, `get_courses`, `get_course_documents`, `read_course_document`, `download_course_document`, `search_documents`, `search_everything`, `get_weekly_report`

**Prompts** — `ochtendbriefing`, `weekbriefing`, `toets_studiehulp`, `quiz_uit_document`, `inbox_opruimen`

Tools die iets versturen of wijzigen hebben MCP-annotaties (`destructiveHint`, `readOnlyHint=false`), zodat je AI-app eerst om bevestiging vraagt.

## Bestanden en de AI

Elke download-tool geeft terug:
1. JSON met naam, type, grootte, `download_url` (1 uur geldig) en `file_token`;
2. de volledige tekst van het bestand (PDF, docx, pptx, xlsx, odt, txt, csv, html, …; max 60 000 tekens);
3. afbeeldingen als beeld, andere kleine bestanden (< 2,5 MB) als ingesloten bestand.

Een `file_token` kun je doorgeven aan `send_message` (als bijlage), `upload_to_my_documents` of `read_file_link`. Zo kan de AI bv. een bijlage van een bericht in Mijn documenten bewaren of doorsturen.

## Omgevingsvariabelen

| Variabele | Standaard | Uitleg |
|---|---|---|
| `MCP_SECRET_KEY` | — | **Verplicht op Vercel.** Versleutelt alle logins en links. |
| `MCP_ISSUER_URL` | Vercel-productieadres | Publieke URL van de server. |
| `ACCESS_TOKEN_TTL_DAYS` | 30 | Hoe lang een toegangstoken geldig is (wordt automatisch vernieuwd). |
| `REFRESH_TOKEN_TTL_DAYS` | 365 | Na zoveel dagen zonder gebruik moet je opnieuw inloggen. |
| `SESSION_TTL_SECONDS` | 21600 | Hoe lang een Smartschool-sessie hergebruikt wordt. |
| `PROBE_INTERVAL_SECONDS` | 900 | Hoe vaak gecontroleerd wordt of de sessie nog leeft. |
| `MCP_MAX_INLINE_BYTES` | 2500000 | Max. grootte van een bestand dat ingesloten wordt. |
| `MCP_FILE_LINK_TTL` | 3600 | Geldigheid van downloadlinks (seconden). |
| `SMARTSCHOOL_TZ` | Europe/Brussels | Tijdzone voor "vandaag". |
| `MCP_TOOLSET` | all | `all` = alle tools, `light` = ±30 kerntools (sneller in ChatGPT), of een kommalijst met toolnamen. |
| `MCP_CACHE_TTL` | 300 | Hoe lang gelezen Smartschool-gegevens per gebruiker bewaard worden (seconden, `0` = uit). |
| `MCP_CACHE_MAX_ENTRIES` | 300 | Max. aantal items in de cache (geheugen begrenzen). |
| `MCP_WORKERS` | 4 | Threads voor parallel ophalen (1–4). |
| `MCP_COMPACT_JSON` | 1 | Compacte JSON zonder `null`-velden (`0` = uit). |
| `MCP_GZIP` | 1 | gzip voor HTTP-antwoorden (`0` = uit). |
| `SMARTSCHOOL_ALLOWED_SUFFIXES` | .smartschool.be | Toegelaten schooldomeinen. |

## Lokaal gebruiken (Claude Desktop, stdio)

Werkt nog net als vroeger: `pip install .` en dan `smartschool-mcp` met `SMARTSCHOOL_USERNAME`, `SMARTSCHOOL_PASSWORD`, `SMARTSCHOOL_MAIN_URL`, `SMARTSCHOOL_MFA`. Met `save_path` of `SMARTSCHOOL_SAVE_DOWNLOADS=1` worden downloads ook lokaal bewaard.

## Veiligheid

- Je wachtwoord staat alleen versleuteld in het token dat je AI-app bewaart; de server slaat niets op.
- Wie `MCP_SECRET_KEY` kent, kan tokens openen: deel hem nooit. Iedereen uitloggen = sleutel veranderen.
- Na een mislukte login wacht de server 15 minuten, zodat je Smartschool-account niet geblokkeerd raakt.
- Downloadlinks werken maar 1 uur.

## Disclaimer

Onofficiële tool, niet verbonden aan Smartschool. Gebruik volgens de regels van je school. De nieuwe schrijf-tools (berichten sturen, Mijn documenten) volgen de officiële `smartschool`-bibliotheek, maar konden niet op een echte school getest worden; meld fouten via GitHub.
