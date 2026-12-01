# Smartschool MCP 1.0

Verbind Claude, ChatGPT en andere AI-apps met **alles** in Smartschool: berichten lezen én sturen, medeleerlingen en leerkrachten, vakken, documenten, punten, planner, agenda, Mijn documenten en Intradesk.

Gebaseerd op [MauroDruwel/smartschool-mcp](https://github.com/MauroDruwel/smartschool-mcp) (MIT). Alle 21 originele tools blijven; er komen **69 nieuwe** bij (90 in totaal) plus 3 nieuwe prompts.

## Wat is er nieuw in 1.0

| Probleem in de basisversie | Oplossing |
|---|---|
| Bijna elke dag opnieuw verbinden | Logins zitten nu versleuteld (AES-256-GCM) in het token zelf. De server bewaart niets in het geheugen, dus een herstart van Vercel logt je niet meer uit. Toegang 30 dagen, automatisch vernieuwd tot 365 dagen. |
| Downloads belandden op de schijf van Vercel | Elk bestand komt rechtstreeks bij de AI: tekst uit PDF/Word/PowerPoint/Excel/OpenDocument, afbeeldingen als beeld, kleine bestanden als bijlage, plus een downloadlink die 1 uur werkt. |
| Kapotte code (`auth.py`, `server.py` hadden syntaxfouten) | Opgelost en getest. |
| Saai Engelstalig inlogscherm | Nieuw Nederlandstalig scherm met Smartschool-logo, toon-wachtwoord, school onthouden, laadindicator. Typ gewoon `mijnschool`. |
| Trage verbinding | Sessies worden 6 uur hergebruikt, de controle-request gebeurt hoogstens elke 15 minuten, en de login van het inlogscherm wordt meteen hergebruikt. |
| Geen logo | Smartschool-logo als MCP-icoon, favicon en op alle pagina's. |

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

## Alle tools

**Berichten** — `get_messages`, `get_message`, `send_message`, `send_message_to_class`, `reply_to_message`, `reply_all_to_message`, `forward_message`, `mark_messages_read`, `mark_message_unread`, `set_message_flag`, `archive_messages`, `delete_message`, `get_unread_count`, `search_all_messages`, `get_inbox_summary`, `get_attachments`, `download_attachment`, `read_all_message_attachments`

**Mensen** — `search_people`, `search_groups`, `get_classmates`, `get_my_profile`, `get_my_teachers`, `find_teacher`, `get_children`, `switch_child`

**Vakken & documenten** — `get_courses`, `list_all_courses_with_ids`, `get_course_overview`, `get_course_documents`, `download_course_document`, `read_course_document`, `read_course_folder`, `search_documents`, `get_recent_documents`, `get_learning_paths`, `get_learning_path`, `get_learning_path_progress`

**Punten & rapporten** — `get_results`, `get_course_averages`, `get_grade_statistics`, `get_results_by_period`, `get_new_results`, `get_result_details`, `calculate_needed_score`, `get_failing_results`, `compare_with_class_average`, `get_reports`, `list_reports_with_ids`, `download_report`, `get_periods`

**Planner & agenda** — `get_schedule`, `get_week_schedule`, `get_schedule_range`, `get_next_lesson`, `get_lesson_details`, `get_lesson_hours`, `get_future_tasks`, `get_planned_elements`, `get_planned_element_details`, `download_planned_attachment`, `get_upcoming_tests`, `get_homework`, `get_free_days`, `get_school_events`, `search_planner`, `get_today_overview`, `get_deadline_radar`, `make_study_plan`, `export_calendar_ics`

**Mijn documenten** — `list_my_documents`, `download_my_document`, `upload_to_my_documents`, `create_my_documents_folder`, `rename_my_document`, `move_my_document`, `trash_my_document`, `set_my_document_favourite`

**Intradesk** — `list_intradesk`, `download_intradesk_file`

**Leerlingvolgsysteem & homepage** — `get_student_notes`, `get_student_absences`, `get_absence_statistics`, `get_student_support_links`, `get_homepage_blocks`, `download_homepage_image`

**Overig** — `search_everything`, `read_file_link`, `check_connection`, `get_school_info`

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
