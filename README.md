# Smartschool MCP 1.2

Verbind Claude, ChatGPT en andere AI-apps met Smartschool: berichten lezen, sturen en beantwoorden, vakken, documenten, punten, planner, toetsen, taken en het examenrooster.

Gebaseerd op [MauroDruwel/smartschool-mcp](https://github.com/MauroDruwel/smartschool-mcp) (MIT). Versie 1.2 is een **slanke kernversie met 34 tools**, gemaakt voor kleine gratis servers (Render 0,1 vCPU / 512 MB, Northflank Sandbox). De 189 extra tools van 1.0/1.1 zijn weg.

## Wat 1.0 bracht (blijft)

- Logins zitten versleuteld (AES-256-GCM) in het token zelf: een herstart logt je niet uit. Toegang 30 dagen, automatisch vernieuwd tot 365 dagen.
- Elk bestand komt rechtstreeks bij de AI: tekst uit PDF/Word/PowerPoint/Excel/OpenDocument, afbeeldingen als beeld, kleine bestanden als bijlage, plus een downloadlink die 1 uur werkt.
- Nederlandstalig inlogscherm met Smartschool-logo; geboortedatum- en 2FA-stap worden ondersteund.
- Sessies worden 6 uur hergebruikt; de controle-request gebeurt hoogstens elke 15 minuten.

## De 34 tools

**Vakken & punten**

- `get_courses` — je vakken met leerkrachten
- `get_results` — je punten, nieuwste eerst (filter op vak, met feedback)
- `get_periods` — periodes van het schooljaar
- `get_reports` — rapporten

**Planner, rooster, toetsen & examens**

- `get_schedule` — lessen van één dag (vandaag, morgen, …)
- `get_week_schedule` — weekrooster (deze of volgende week)
- `get_future_tasks` — komende taken per dag en vak
- `get_planned_elements` — alles in de planner: taken, toetsen, activiteiten, vrije dagen
- `get_planned_element_details` — één planner-item volledig: beschrijving, bijlagen, links
- `download_planned_attachment` — bijlage van een planner-item downloaden
- `get_upcoming_tests` — komende toetsen en examens met de leerstof
- `get_homework` — taken en to-do's die binnenkort af moeten
- `get_exam_schedule` — examenrooster: examenperiodes en alle toetsen per dag

**Berichten**

- `get_messages` — berichten oplijsten (inbox, verzonden, …; zoeken op onderwerp/afzender)
- `get_message` — één bericht volledig lezen
- `get_unread_count` — aantal ongelezen berichten en van wie
- `get_attachments` — bijlagen van een bericht
- `download_attachment` — bijlage van een bericht downloaden
- `mark_messages_read` — berichten als gelezen markeren
- `send_message` — bericht sturen (altijd eerst bevestigen)
- `reply_to_message` — antwoorden op een bericht (altijd eerst bevestigen)

**Documenten & leerpaden**

- `get_course_documents` — door de Documenten van een vak bladeren
- `search_documents` — documenten zoeken op naam in alle vakken
- `read_course_document` — een document lezen als tekst
- `download_course_document` — een document downloaden
- `get_learning_paths` — leerpaden van een vak
- `get_learning_path` — inhoud en voortgang van één leerpad

**School, LVS & kinderen**

- `get_homepage_blocks` — blokken "in de kijker" op de startpagina (menu, kalender, …)
- `download_homepage_image` — afbeelding uit zo'n blok bekijken
- `get_student_support_links` — hulplinks van de school
- `get_student_notes` — notities uit het leerlingvolgsysteem (LVS)
- `get_student_absences` — afwezigheden (LVS)
- `get_children` — gekoppelde kinderen (ouderaccount)
- `switch_child` — naar een ander kind wisselen

**Prompts** — `ochtendbriefing`, `weekbriefing`

Tools die iets versturen of wijzigen hebben MCP-annotaties (`readOnlyHint=false`), zodat je AI-app eerst om bevestiging vraagt. `MCP_TOOLSET=light` houdt er 15 over: `get_courses`, `get_results`, `get_schedule`, `get_week_schedule`, `get_planned_elements`, `get_upcoming_tests`, `get_homework`, `get_exam_schedule`, `get_messages`, `get_message`, `send_message`, `reply_to_message`, `get_course_documents`, `search_documents`, `read_course_document`.

## Klein en snel (1.2)

- **34 tools** in plaats van 223: de ±21 originele tools plus berichten sturen/antwoorden, documenten zoeken/lezen, weekrooster, toetsen, taken en het examenrooster. Flashcards, oefentoetsen, simulaties, statistieken, dashboards, vergelijkingen, concepten en bulkacties zijn weg (de code wordt niet eens meer geladen).
- **Korte toolbeschrijvingen**: het `tools/list`-antwoord is 16 KB in plaats van 102 KB (±3 KB met gzip).
- **Minder geheugen**: ±72 MB na opstarten + `tools/list` (1.1: ±79 MB). Het grootste deel is de MCP-SDK en de `smartschool`-bibliotheek zelf.
- **Kleine cache per gebruiker** (`MCP_CACHE_TTL`, standaard 300 s; max. `MCP_CACHE_MAX_ENTRIES` = 100 items, nooit ruwe bestanden): vakkenlijst, planner, documentenbomen. Versturen wist de betrokken cache meteen.
- **2 threads** (`MCP_WORKERS`) voor `search_documents` over alle vakken.
- **Compacte JSON** zonder inspringing en `null`-velden (`MCP_COMPACT_JSON=0` = uit) en **gzip** vanaf 1 KB (`MCP_GZIP=0` = uit).
- Zware bibliotheken (pypdf, …) worden pas geladen als ze nodig zijn.

## Hosten op Northflank

Het gratis *Sandbox*-plan van Northflank geeft een service met **nf-compute-50** (0,5 vCPU, 1 GB RAM): 5× meer CPU en 2× meer geheugen dan Render gratis. De repo bevat een `Dockerfile` (python:3.12-slim, niet-root gebruiker, poort 8080).

1. Maak een account op [northflank.com](https://northflank.com) en koppel je GitHub-account (*Account settings → Git → GitHub*). Geef toegang tot de repo **Renefffes/Smartschool-**.
2. Maak een project (regio naar keuze, bv. Europe) → *Create new → Service → Combined service* (bouwen + draaien).
3. **Repository**: `Renefffes/Smartschool-`, branch `main`.
4. **Build type**: *Dockerfile*, pad `/Dockerfile`, build context `/`.
5. **Networking / Ports**: poort `8080`, protocol **HTTP**, vink **Publicly expose this port** aan. Northflank geeft je dan een adres zoals `https://p01--smartschool--xxxx.code.run`.
6. **Resources / Compute plan**: `nf-compute-50`, 1 instance.
7. **Environment variables** (*Runtime variables*):
   - `MCP_SECRET_KEY` = een lange willekeurige tekst van minstens 40 tekens. **Verander deze nooit meer**, anders moet iedereen opnieuw inloggen.
   - `MCP_ISSUER_URL` = het `https://…code.run`-adres van stap 5, **zonder `/` op het einde**. Zodra deze variabele bestaat, staat de OAuth-login automatisch aan.
   - `PORT` hoeft niet: de container luistert standaard op 8080.
8. **Health checks**: voeg een *Readiness*- (en eventueel *Liveness*-)check toe: type HTTP, poort 8080, pad `/health`.
9. *Create service*. Na de build open je `https://…code.run/health`; je ziet `{"ok":true,"version":"1.2.0","secret_key":true}`.
10. **Verbinden in Claude/ChatGPT**: connector-URL `https://…code.run/mcp` → log in op het Smartschool-scherm.

Weet je het adres pas na de eerste deploy? Maak de service, kopieer het adres, zet `MCP_ISSUER_URL` en herstart de service. Elke push naar `main` bouwt en deployt automatisch opnieuw.

## Gratis op Render (0,1 vCPU, 512 MB)

1. *New → Web Service* → kies je GitHub-repo.
2. **Build Command**: `pip install -r requirements.txt`
3. **Start Command**: `uvicorn app:app --host 0.0.0.0 --port $PORT --workers 1` (één worker: de cache en sessies leven in dat ene proces en het geheugen blijft laag).
4. **Environment**: `MCP_SECRET_KEY` = een lange willekeurige tekst (min. 40 tekens). De OAuth-login gaat vanzelf aan; het adres komt uit `RENDER_EXTERNAL_URL`.
5. **Health Check Path**: `/health`
6. **Wakker houden**: een gratis Render-service slaapt na 15 minuten zonder verkeer en de eerste oproep duurt dan ±30-60 s. Laat een gratis pinger (bv. [UptimeRobot](https://uptimerobot.com) of [cron-job.org](https://cron-job.org)) elke **10 minuten** `https://<jouw-service>.onrender.com/health` openen. `/health` raakt Smartschool niet aan en logt niemand in.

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

## Bestanden en de AI

Elke download-tool geeft terug:
1. JSON met naam, type, grootte, `download_url` (1 uur geldig) en `file_token`;
2. de volledige tekst van het bestand (PDF, docx, pptx, xlsx, odt, txt, csv, html, …; max 60 000 tekens);
3. afbeeldingen als beeld, andere kleine bestanden (< 2,5 MB) als ingesloten bestand.

Een `file_token` kun je doorgeven aan `send_message` of `reply_to_message` als bijlage. Zo kan de AI bv. een bijlage van een bericht meesturen in een antwoord.

## Omgevingsvariabelen

| Variabele | Standaard | Uitleg |
|---|---|---|
| `MCP_SECRET_KEY` | — | **Verplicht op elke host** (Vercel, Render, Northflank). Versleutelt alle logins en links. |
| `MCP_ISSUER_URL` | Vercel-/Render-adres | Publieke URL van de server, zonder `/` op het einde. Staat hij ingesteld, dan staat de OAuth-login automatisch aan (op elke host). |
| `MCP_UNIVERSAL` | automatisch | `1` = OAuth-login altijd aan, `0` = altijd uit. Zonder waarde: aan als `MCP_ISSUER_URL` gezet is, of op Vercel/Render. |
| `ACCESS_TOKEN_TTL_DAYS` | 30 | Hoe lang een toegangstoken geldig is (wordt automatisch vernieuwd). |
| `REFRESH_TOKEN_TTL_DAYS` | 365 | Na zoveel dagen zonder gebruik moet je opnieuw inloggen. |
| `SESSION_TTL_SECONDS` | 21600 | Hoe lang een Smartschool-sessie hergebruikt wordt. |
| `PROBE_INTERVAL_SECONDS` | 900 | Hoe vaak gecontroleerd wordt of de sessie nog leeft. |
| `MCP_MAX_INLINE_BYTES` | 2500000 | Max. grootte van een bestand dat ingesloten wordt. |
| `MCP_FILE_LINK_TTL` | 3600 | Geldigheid van downloadlinks (seconden). |
| `SMARTSCHOOL_TZ` | Europe/Brussels | Tijdzone voor "vandaag". |
| `MCP_TOOLSET` | all | `all` = alle 34 tools, `light` = 15 kerntools, of een kommalijst met toolnamen. |
| `MCP_CACHE_TTL` | 300 | Hoe lang gelezen Smartschool-gegevens per gebruiker bewaard worden (seconden, `0` = uit). |
| `MCP_CACHE_MAX_ENTRIES` | 100 | Max. aantal items in de cache (geheugen begrenzen). |
| `MCP_WORKERS` | 2 | Threads voor parallel ophalen bij `search_documents` (1–4). |
| `MCP_COMPACT_JSON` | 1 | Compacte JSON zonder `null`-velden (`0` = uit). |
| `MCP_GZIP` | 1 | gzip voor HTTP-antwoorden (`0` = uit). |
| `SMARTSCHOOL_ALLOWED_SUFFIXES` | .smartschool.be | Toegelaten schooldomeinen. |

## Lokaal gebruiken (Claude Desktop, stdio)

Werkt nog net als vroeger: `pip install .` en dan `smartschool-mcp` met `SMARTSCHOOL_USERNAME`, `SMARTSCHOOL_PASSWORD`, `SMARTSCHOOL_MAIN_URL`, `SMARTSCHOOL_MFA`. Met `save_path` of `SMARTSCHOOL_SAVE_DOWNLOADS=1` worden downloads ook lokaal bewaard.

## Veiligheid

- Je wachtwoord staat alleen versleuteld in het token dat je AI-app bewaart; de server slaat niets op.
- Wie `MCP_SECRET_KEY` kent, kan tokens openen: deel hem nooit. Iedereen uitloggen = sleutel veranderen.
- Een wachtwoord dat Smartschool weigerde, wordt nooit opnieuw gestuurd. Na 3 verschillende foute wachtwoorden wacht de server 15 minuten, zodat je Smartschool-account niet geblokkeerd raakt.
- Downloadlinks werken maar 1 uur.

## Disclaimer

Onofficiële tool, niet verbonden aan Smartschool. Gebruik volgens de regels van je school. De schrijf-tools (berichten sturen en beantwoorden) volgen de officiële `smartschool`-bibliotheek, maar konden niet op een echte school getest worden; meld fouten via GitHub.
