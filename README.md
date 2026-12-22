# Masszázs Szalon

## Alkalmazás

FastAPI-, SQLAlchemy- és Streamlit-alapú masszázsszalon időpontfoglaló rendszer.
Fiktív szolgáltatások, masszőrök és vendégek is használhatók. Az alkalmazási adatok
kezdőállománya a projektben lévő helyi SQLite-adatbázisból vagy az API POST végpontjain
keresztül felvihető adatokból származik.

Fő funkciók:

- szolgáltatások, masszőrök és vendégek felvétele;
- masszőrhöz kötött időpontfoglalás;
- foglalás lemondása;
- foglalt időpontok ütközésellenőrzése;
- szolgáltatásonkénti statisztika és diagram.

### Követett adatút

`Streamlit frontend -> FastAPI végpont -> BookingService / útvonal-feldolgozás ->
SQLAlchemy Session -> adatbázis -> JSON válasz -> Streamlit nézet`.

A frontend kizárólag HTTP-n keresztül használja a saját API-t; az adatbázist nem kezeli.

### Témaspecifikus feldolgozási szabály

Egy foglalást csak akkor lehet rögzíteni, ha a kiválasztott masszőr aktív, a vendég,
masszőr és szolgáltatás létezik, és a javasolt időintervallum nem metszi ugyanannál
masszőrnél egy már `booked` állapotú foglalást.

A bemenet: vendég-, masszőr- és szolgáltatásazonosító, valamint kezdési időpont.
A korlát: a szolgáltatás időtartama 15–240 perc, az ütközés vizsgálata félnyitott
intervallumok szerint történik. Éles átfedés esetén a rendszer `ValueError` kivételt
dob; az API ezt `400 Bad Request` válasszal küldi vissza. Ha az intervallumok pontosan
egymás után végződnek/kezdődnek, nincs ütközés.

Példa: 10:00–11:00 foglalás után 11:00–12:00 elfogadható, 10:30–11:30 viszont
visszautasított.

### Paradigmák és kódszervezés

- **Procedurális:** a `BookingService.create_appointment()` működési lépésekre bontott
  ellenőrző és mentő munkafolyamat; a karbantartás `replace_database()` lépésorientált
  függvénye.
- **Funkcionális:** a tiszta `normalize_datetime()` és `intervals_overlap()` függvények
  mellékhatás nélkül számítják a dátum normalizálását és az intervallum átfedését.
- **Objektumorientált:** a saját működésű `BookingService`, `MaintenanceController`,
  `NeonProvider`, `RenderProvider` és `BackupManager` osztályok.

## API-végpontok

| Metódus | Útvonal | Feladat |
| --- | --- | --- |
| GET | `/` | Alkalmazási üzenet |
| GET | `/health` | Állapotellenőrzés |
| GET/POST | `/services/` | Szolgáltatások listázása és létrehozása |
| GET/POST | `/customers/` | Vendégek listázása és létrehozása |
| GET/POST | `/masseurs/` | Aktív masszőrök listázása és létrehozása |
| GET | `/appointments/` | Foglalások listázása |
| POST | `/appointments/` | Új foglalás létrehozása |
| DELETE | `/appointments/{appointment_id}` | Foglalás lemondása |

## Környezet

Támogatott Python-verzió: **Python 3.12**. A rögzített csomagok a
[requirements.txt](requirements.txt) fájlban találhatók.

Telepítési parancsok Linuxon:

A tároló gyökérkönyvtárából futtassa:

```bash
python3 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

A `.env` és a virtuális környezet nem kerülhet Gitbe. PostgreSQL használatkor telepítse
a `pg_dump` és `pg_restore` kliensprogramokat. A helyi fejlesztés alapértelmezett
SQLite-adatbázisa: `backend/massage_salon.db`.

## Helyi futtatás és leállítás

Indítás két terminálból:

```bash
uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501
```

Teljes indító:

```bash
python start.py
```

Az indítószkript elindítja a backendet és a frontendet. Ha a Neon környezetváltozók
be vannak állítva, elindítja a karbantartót is. A karbantartó induláskor, majd az
ütemezett ellenőrzések során feldolgozza az engedélyezett, befejezetlen
adatbáziscseréhez tartozó kérelmet. Leállítás: `Ctrl+C`.

API dokumentáció helyben: `http://127.0.0.1:8000/docs`.

## Tesztelés

```bash
python -m pytest
```

A tesztek ellenőrzik a téma ütközési szabályát, az adatbázisműveleteket,
API-integrációt, mentési hibákat, átmeneti szolgáltatóhibákat és a cserehiba-kezelést.
Minden külső szolgáltatást és hálózati hívást mockolt vagy helyi tesztadatbázisban
helyettesít a tesztcsomag.

## Karbantartás

```bash
python -m maintenance
```

A karbantartó induláskor, majd APSchedulerrel alapértelmezés szerint 30 percenként
aszinkron módon ellenőrzi a Neon-projekt állapotát. Sikeres ellenőrzés után
feldolgozza a `maintenance/maintenance_state.json` fájlban lévő, előzetesen
engedélyezett és befejezetlen kérelmet. Engedély nélküli, már teljesített kérés, hiányzó
kérés vagy sikertelen állapotellenőrzés nem indít adatbáziscserét. Cserehiba esetén a
hiba naplózódik, és az ütemező a következő ciklusban folytatási kísérletet tesz.
Minden hálózati művelethez `httpx.AsyncClient` és időkorlát tartozik.

Az ellenőrzés időköze a `MAINTENANCE_INTERVAL_MINUTES` változóval állítható
(alapértéke 30 perc). Ha a Neon API `expires_at` mezőt ad vissza, a vezérlő UTC-re
normalizálva figyelmeztet, ha a lejárat a `MAINTENANCE_EXPIRY_WARNING_DAYS` napon
belül várható (alapértéke 7). A `consumption_period_end` a számlázási időszak végét
jelöli, nem a projekt lejáratát.

Az új Neon-projekt az aktuális projekt régióját és PostgreSQL-verzióját örökli. A
compute tartomány a `NEON_COMPUTE_MIN_CU` és `NEON_COMPUTE_MAX_CU` változóval
adható meg; az alapérték 0.25–1 CU. A `NEON_MAX_PROJECTS` értékét a Neon-fiók tényleges
projektlimitjére kell beállítani. A vezérlő az API-ból lekéri az összes aktív projektet,
és csak akkor folytatja a cserét, ha még egy projekt belefér. A [Neon projektlista API](https://neon.com/docs/reference/api/projects/list-projects)
nem adja vissza az adott csomaghoz tartozó effektív limitet; a csomagkorlátok a
[Neon plans dokumentációban](https://neon.com/docs/introduction/plans) találhatók.
Ezért hiányzó vagy hibás beállításnál a program az adatbázis-írások letiltása előtt
leáll.

A mentés formátuma PostgreSQL esetén `pg_dump --format=custom` fájl a `backups/`
mappában, helyi SQLite esetén a mentett fájl másolata. PostgreSQL-csere előtt a
vezérlő lekéri a forrásadatbázis méretét, majd a mentési köteten legalább a becsült
adatbázisméret plusz 20% vagy 128 MiB (amelyik nagyobb) szabad helyet követel meg.
Elégtelen tárhely esetén a csere az írások letiltása előtt leáll.

A cserefutás titokmentes, tartós eseménynaplója a
`maintenance/logs/replacement.jsonl` fájlba kerül. Kizárólag UTC időpontot,
engedélyezett kérésazonosítót vagy annak rövid hashét, eseményt és cserefázist rögzít;
kapcsolati URL-eket, API-kulcsokat és kivételszövegeket nem ír bele. A naplófájl nincs
Gitben követve.

Éles adatbáziscserénél először telepítse Renderre azt a backend-verziót, amely a
`/health` válaszban `write_gate: "database_row_lock_v1"` mezőt ad. A karbantartó ezt
ellenőrzi, és enélkül nem kezdi meg az írások lezárását. A `.env` fájlban a
`RENDER_BACKEND_URL` értéke a Render backend címe legyen.

Félbeszakadt csere folytatása: először ellenőrizze a mentés és a
`maintenance_state.json` állapotát. A vezérlő nem hoz új projektet, ha a
`run_state.json` már rögzíti a projektlétrehozás kezdetét vagy célazonosítóját;
bizonytalan létrehozásnál a szolgáltatói API-val egyeztet, nem indít vakon új
projektet. Sikeres csere után a vezérlő a helyi `.env` `NEON_PROJECT_ID` és
`NEON_DIRECT_URL` értékét is az új aktív projektre állítja. Sikertelen átállásnál a
karbantartási állapot aktív marad, és csak az ellenőrzött futás folytathatja. Ne
indítsa el a karbantartót korábban jóváhagyott vagy ismeretlen tartalmú
`maintenance/maintenance_state.json` fájllal; az adatbáziscsere valós Neon- és
Render-erőforrásokat módosít. A kérés- és futásállapot-fájlok nincsenek Gitbe véve.

## GitHub Actions és hibajavítás igazolása

[python-tests.yml](.github/workflows/python-tests.yml)
munkafolyamat minden `push` és `pull_request` esetén Python 3.12-t állít be,
telepíti a függőségeket és lefuttatja a közös pytest csomagot.

### Dokumentált CI-hibajavítás

Szándékos, külön `ci-demo-maintenance` ágon végzett hibafeltárási próba:

- A [7b515ec](https://github.com/millaszekely/massage-salon/commit/7b515ec)
  commit szándékosan zárt intervallumként kezelte a foglalás végét. A már meglévő
  paraméterezett teszt az egymás után következő foglalásnál hibát jelzett:
  [sikertelen CI-futás](https://github.com/millaszekely/massage-salon/actions/runs/50610796736).
- A javítás visszaállította a félig nyitott intervallum feltételét (`<`), így a
  pontosan egymás után kezdődő foglalások nem ütköznek. A [e4635c3](https://github.com/millaszekely/massage-salon/commit/e4635c3)
  javító commit [sikeres CI-futása](https://github.com/millaszekely/massage-salon/actions/runs/50611046166)
  minden tesztet lefuttatott. Helyben a teljes csomag eredménye 40 sikeres teszt.

A korábbi sikertelen futások a tesztkörnyezetből hiányzó mockolt Neon-konfiguráció
miatt buktak el; ezek nem a szándékosan előidézett hibafeltárási próba részei.

1. A [f003b71](https://github.com/millaszekely/massage-salon/commit/f003b71)
   commitban bekerült a GitHub Actions workflow. A hozzá tartozó
   [50592295823](https://github.com/millaszekely/massage-salon/actions/runs/50592295823)
   futás sikertelen volt: a `test_controller_restores_to_test_branch` teszt
   a karbantartási vezérlő létrehozásakor nem kapott mockolt Neon API-kulcsot.
2. A [2214f7d](https://github.com/millaszekely/massage-salon/commit/2214f7d)
   javításban a teszt a `NEON_API_KEY` értékét mockolta. A
   [50592853386](https://github.com/millaszekely/massage-salon/actions/runs/50592853386)
   futás még sikertelen volt, mert hiányzott a mockolt `NEON_PROJECT_ID`.
3. A [2b0e72d](https://github.com/millaszekely/massage-salon/commit/2b0e72d)
   javítás beállította a hiányzó projektazonosítót is. Ezt követően a
   [50593096692](https://github.com/millaszekely/massage-salon/actions/runs/50593096692)
   futás sikeres lett.
4. A későbbi [fead854](https://github.com/millaszekely/massage-salon/commit/fead854)
   és [c71eb05](https://github.com/millaszekely/massage-salon/commit/c71eb05)
   commitokhoz tartozó
   [50594582839](https://github.com/millaszekely/massage-salon/actions/runs/50594582839)
   és
   [50602489051](https://github.com/millaszekely/massage-salon/actions/runs/50602489051)
   futások szintén sikeresek.

## Felhős telepítés

A rendeltetésszerű leadás:

- frontend: Streamlit Community Cloud;
- backend: Render;
- tartós adatbázis: Neon PostgreSQL.

A tényleges URL-eket a telepítés után kell rögzíteni:

- Streamlit frontend: https://massage-salon-rltuykmq8rn6ktwncvenpz.streamlit.app/
- Render backend: https://massage-salon-24pi.onrender.com/
- Aktív Neon projektazonosító: a `.env`-ből, Gitbe nem kerülhet.

Ellenőrzés 2026-12-20:

- A Render `/health` végpont állapotválasza tartalmazza a
  `write_gate: "database_row_lock_v1"` mezőt, amely a karbantartási írásvédelmet
  jelzi.
- A telepített Render backend `/services/` végpontja visszaolvasta a Neon/PostgreSQL
  fiktív kezdeti szolgáltatási adatot.
- A Streamlit alkalmazás elérési URL-je aktivált; a böngésző első megnyitáskor
  Streamlit Cloud-hitelesítési átirányítást használhat. A bemutatóhoz és az oktatói
  ellenőrzéshez biztosítani kell a szolgáltatáson belüli hozzáférést.

A backend újraindításakor és újratelepítésekor a Neon PostgreSQL-adatbázis marad meg.
SQLite fájl kizárólag helyi fejlesztéshez vagy teszteléshez használható.

## Teljes cserepróba

A teljes Neon–Render cserepróba 2026-12-20-án sikeresen lefutott:

- Neon forrásprojekt: `twilight-glade-91177265`; új célprojekt:
  `nameless-silence-50963428`.
- A végső PostgreSQL-mentés elkészült: `backups/massage_salon_postgres_20261220_112059.dump`.
  A mentés helyi, Gitben nem követett fájl.
- A céladatbázis visszaállítása után a vezérlő az összes táblához igazítja az
  automatikus ID-sorozatokat a meglévő rekordokhoz.
- A Render deploy sikeres lett (`dep-dcjqrkqvcj2c73esgml0`), és az API adatai
  pontosan egyeznek az új Neon-adatbázissal.
- Ellenőrzött rekordszámok: 3 ügyfél, 1 masszőr, 1 szolgáltatás és 3 foglalás;
  foglalási átfedés nem volt.
- Az új adatbázisba végzett próbaírás sikeres volt és visszagörgetődött. Az új
  adatbázis írásvédelme feloldott. A régi forrásprojekt megmaradt, írásvédett, és
  nem lett törölve.
- A karbantartási futás és a kérelem `completed` állapotba került. Az első próbaírás
  feltárta a PostgreSQL-sorozatok eltérését; a javítás utáni folytatás minden
  utóellenőrzése sikeres.

Az ellenőrzés titok- és személyesadat-mentes eredményei: a fenti projektazonosítók,
rekordszámok és állapotok. Az API-kulcsok és kapcsolati URL-ek továbbra is csak a
Gitből kizárt `.env` fájlban szerepelnek. A csereprogram a következő lépéseket végzi:

1. forrás- és backendazonosító, engedély és mentési hely ellenőrzése;
2. új alkalmazási írások tiltása és végső PostgreSQL mentés;
3. új Neon-példány létrehozása vagy nyilvántartott félbeszakadt létrehozás folytatása;
4. mentés visszaállítása az új célba, majd az automatikus ID-sorozatok szinkronizálása;
5. rekordszám-, rekord-, kapcsolati és ütközési szabály ellenőrzése;
6. Render `DATABASE_URL` frissítése és új telepítés;
7. az API-adatok és az új adatbázis összevetése;
8. kontrollált próbaírás az új adatbázisba;
9. siker rögzítése és karbantartási kérés lezárása.

## Tervezési döntések

1. **Neon PostgreSQL és Render leválasztása.** Alternatíva volt a helyi SQLite Render
   fájlrendszerén történő tárolása, de az nem tartós és nem támogatja a példánycserét.
   Helyi fejlesztéshez SQLite maradt, telepítéshez Neon PostgreSQL.
2. **Foglalási ütközés központi szolgáltatásrétege.** A határidő ellenőrzése nem az
   útvonalban vagy a frontendben, hanem a `BookingService` osztályban található, így az
   API és a tesztek ugyanazt a szabályt használják.
3. **Külön karbantartó vezérlő.** A cserét nem a backend végpontja végzi; önálló
   programról indul, előre engedélyezett kéréshez kötött, és csak szolgáltatói API-kon
   keresztül módosítja az erőforrásokat.

## Források és AI-használat

- AI: GitHub Copilot és Pylance használatával kód- és dokumentáció-kiegészítés történt.
  A generált kódot kézi ellenőrzés és pytest lefuttatása követett.
- Adatok: fiktív masszázsszalonadatok és a projektben található tesztadatbázis.
- Külső minták és források: FastAPI, SQLAlchemy, Streamlit, pytest, APScheduler és
  Neon/Render hivatalos dokumentációja.