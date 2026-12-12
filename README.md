# Kiadásőr

A Kiadásőr aszinkron CSV-importáló és kiadásösszesítő. A magyar nyelvű webes felületen feltölthetsz tranzakciófájlt, követheted a feldolgozást, és hónap szerint lekérheted a kiadásaidat.

## Az adatok útja

```mermaid
flowchart LR
    Client[Webes felület, Swagger UI vagy curl] -->|POST /imports| API[FastAPI]
    API -->|CSV és PENDING feladat| Jobs[(PostgreSQL jobs)]
    API -->|202 és job_id| Client
    Jobs -->|Legrégebbi feladat atomi lefoglalása| Worker[Python Worker]
    Worker -->|Teljes fájl ellenőrzése| Valid{Minden sor érvényes?}
    Valid -->|Igen| Commit[Közös adatbázis-tranzakció]
    Commit -->|Egyedi tételek| Transactions[(PostgreSQL transactions)]
    Commit -->|COMPLETED és darabszámok| Jobs
    Valid -->|Nem| Error[FAILED, sorszám és hibaüzenet]
    Error --> Jobs
    Jobs -->|Feladatállapot| API
    Transactions -->|Havi összesítés| API
```

A PostgreSQL tartós feladatsorként működik, így az API a Worker leállása alatt is fogad feltöltéseket. Környezetenként egy Worker dolgozik. Induláskor a PostgreSQL-ben munkamenetzárat szerez, majd visszaállítja a félbemaradt `PROCESSING` feladatokat `PENDING` állapotba. A fájl teljes ellenőrzése megelőzi a beszúrást. Az egyedi azonosítójú tételek és a sikeres feladat eredménye egyszerre válnak láthatóvá.

## Indítás friss klónból

Ubuntu vagy WSL, működő Docker Engine és a `--wait` kapcsolót támogató Docker Compose plugin szükséges. A példák `curl`, `openssl` és Python 3 parancsokat használnak. A parancsokat a repository gyökérkönyvtárából futtasd.

```sh
test -e .env || cp .env.example .env
sh deploy/init-secrets.sh
docker compose up --build -d --wait
curl -fsS http://127.0.0.1:8000/health
```

A `/health` üzemkész állapotban `200` választ ad.

```json
{"status":"ok","version":"0.1.0"}
```

Adatbázis-kapcsolati hiba esetén `503` és `{"status":"unavailable","version":"0.1.0"}` a válasz. A táblák a PostgreSQL-kötet első inicializálásakor jönnek létre. Az alapértelmezett példányhoz a [webes felület](http://127.0.0.1:8000/) és a [Swagger UI](http://127.0.0.1:8000/docs) is elérhető.

A jelszó-előkészítés környezetenként külön véletlen jelszót hoz létre, a meglévő fájlokat megőrzi. A Compose egyenként csatolja a fájlokat a konténerekhez. A gazdagépen a `deploy/secrets/` könyvtár jogosultsága `0700`. [Docker Compose secrets](https://docs.docker.com/compose/how-tos/use-secrets/)

A leállítás megtartja az adatbáziskötetet.

```sh
docker compose down
```

## Dev és prod egymás mellett

Futtasd a fenti jelszó-előkészítést, majd indítsd el a két helyi demonstrációs környezetet. A fejlesztői fájlfigyeléshez Docker Compose 2.32.0 vagy újabb szükséges.

```sh
docker compose -p kiadasor-dev --env-file deploy/dev.env up --build -d --wait
docker compose -p kiadasor-prod --env-file deploy/prod.env up --build -d --wait
```

A fejlesztői fájlfigyelést külön terminálban indíthatod el.

```sh
docker compose -p kiadasor-dev --env-file deploy/dev.env watch --no-up
```

A böngésző a HTML-, CSS- és JavaScript-fájlok mentésekor automatikusan frissíti a fejlesztői oldalt. A fájlfigyelő Python-módosításkor újraindítja az API-t és a Workert, a `requirements.txt` vagy a `Dockerfile` változásakor pedig újraépíti őket. A `Ctrl+C` leállítja a fájlfigyelőt, a konténerek tovább futnak. [Docker Compose Watch](https://docs.docker.com/compose/how-tos/file-watch/)

| Projekt | Webes felület | Swagger UI | Adatbáziskötet |
| --- | --- | --- | --- |
| `kiadasor-dev` | [127.0.0.1:8001](http://127.0.0.1:8001/) | [127.0.0.1:8001/docs](http://127.0.0.1:8001/docs) | `kiadasor-dev_database` |
| `kiadasor-prod` | [127.0.0.1:8002](http://127.0.0.1:8002/) | [127.0.0.1:8002/docs](http://127.0.0.1:8002/docs) | `kiadasor-prod_database` |

A dev API és Worker saját helyi image-et használ, és csak olvasható csatoláson keresztül éri el a forrásfájlokat. A prod API és Worker a helyben épített `kiadasor:0.1.0` image-et használja. A két Compose-projekt saját hálózatot és PostgreSQL-kötetet kap. A PostgreSQL-t csak a saját projekt belső hálózatához csatlakozó konténerek érik el.

```sh
docker compose -p kiadasor-dev --env-file deploy/dev.env down
docker compose -p kiadasor-prod --env-file deploy/prod.env down
```

## Próbaimport böngészőből

Válassz egy CSV-fájlt, majd kattints az **Importálás indítása** gombra. Az import állapota a fájlválasztó alatt jelenik meg és automatikusan frissül. Sikeres import után láthatod az új és a kihagyott sorok számát, hibás fájlnál az érintett sort és a hiba okát.

A **Havi kiadások** résznél a nyilakkal léphetsz az előző vagy a következő hónapra. Az összeg alatti sáv a kiadások kategóriánkénti megoszlását mutatja. A lista a legnagyobb kiadással kezdődik.

## Próbaimport és kimutatás parancssorból

A feltöltés `multipart/form-data` formátumban, `file` mezőben várja a CSV-t. A fájlméret legfeljebb **1 MiB (1 048 576 bájt)**. A teljes multipart kérésben ezen felül 16 KiB jut a keretezésre. A túl nagy feltöltés `413` választ kap. A fájl legyen vesszővel tagolt UTF-8 CSV `transaction_id,date,category,amount_huf` fejléccel. A dátum alakja `ÉÉÉÉ-HH-NN`, az összeg pozitív egész forint. A hiba sorszáma a fájl első sorától, a fejlécet is beszámítva értendő.

Az alábbi példák egymás után futtathatók üres adatbázison. Dev használatához állítsd a `BASE` portját `8001`-re.

```sh
BASE=http://127.0.0.1:8000
upload() {
    curl -fsS -w '%{stderr}HTTP %{http_code}\n' -F "file=@$1;type=text/csv" "$BASE/imports" |
        python3 -c 'import json, sys; print(json.load(sys.stdin)["job_id"])'
}
job_status() {
    curl -fsS "$BASE/imports/$1" && printf '\n'
}
```

### 1. Feltöltés, állapotkövetés és ismétlés

```sh
JOB=$(upload samples/december.csv)
job_status "$JOB"
```

A feltöltés `202 Accepted` választ ad `{"job_id":"<UUID>"}` törzzsel. Az első lekérdezésnél még előfordulhat `PENDING` vagy `PROCESSING`. Ismételd a `job_status "$JOB"` kérést a végállapotig.

```json
{"job_id":"<UUID>","status":"COMPLETED","result":{"inserted_rows":3,"skipped_rows":0}}
```

```sh
REPEAT=$(upload samples/december.csv)
job_status "$REPEAT"
```

```json
{"job_id":"<új UUID>","status":"COMPLETED","result":{"inserted_rows":0,"skipped_rows":3}}
```

### 2. Havi kimutatás

A novemberi minta külön hónapba kerül. Várd meg a `COMPLETED` állapotát, majd kérd le újra a decemberi összesítést.

```sh
NOVEMBER=$(upload samples/november.csv)
job_status "$NOVEMBER"
curl -fsS "$BASE/summary?month=2026-12"
```

```json
{"month":"2026-12","transaction_count":3,"total_huf":2500,"categories":[{"category":"étkezés","total_huf":2000},{"category":"utazás","total_huf":500}]}
```

### 3. Hibás import javítása

```sh
INVALID=$(upload samples/invalid.csv)
job_status "$INVALID"
curl -fsS "$BASE/summary?month=2026-12"
```

```json
{"job_id":"<UUID>","status":"FAILED","error":{"line":3,"message":"Az összeg pozitív egész forint legyen a megengedett tartományban."}}
```

A második adatsor a fájl 3. sora. A havi összeg a `FAILED` állapot után is `2500`, a tételszám `3`.

```sh
CORRECTED=$(upload samples/corrected.csv)
job_status "$CORRECTED"
curl -fsS "$BASE/summary?month=2026-12"
```

A javított fájl eredménye `COMPLETED`, `inserted_rows: 2` és `skipped_rows: 0`. A havi tételszám `5`, a teljes összeg `3200` Ft.

## Automatizált tesztek

Az egységtesztekhez Python 3.12 és a `venv` modul szükséges. A tesztek ellenőrzik a CSV-validálást, a havi lekérdezés dátumparamétereit és az összesítést. Az egységtesztek adatbázis nélkül futnak.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-test.txt
python -m pytest -v
```

Az integrációs teszthez ugyanebben a virtuális környezetben futtasd a `sh tests/run_e2e.sh` parancsot. A szkript az API-t és a Workert a közös alkalmazás-image-ből, friss PostgreSQL-adatbázissal indítja el. A teszt HTTP-n, importonként legfeljebb 15 másodpercig vár a végállapotra. Ellenőrzi az ismételt feltöltést, a hónaphatárokat, valamint a hibás fájl elutasítását és javítását. A naplóban a feltöltés, az eredmény és a havi összeg is látszik. A szkript a futás végén eltávolítja a tesztkörnyezetet az adatbáziskötettel együtt.

A GitHub Actions minden push és pull request esetén futtatja mindkét tesztcsomagot. A workflow egyszer építi meg a közös alkalmazás-image-et. Az integrációs szkript ellenőrzi, hogy az API és a Worker is ezt az image-et indította el. [GitHub Actions workflow](.github/workflows/tests.yml)

## DevSecOps és konténerkiadás

A Trivy a tesztelt image-ről teljes JSON-jelentést és CycloneDX SBOM-ot készít. A javítással rendelkező `HIGH` vagy `CRITICAL` találat az alapimage rendszercsomagjai és a Python-függőségek esetében is blokkolja a kiadást. A Gitleaks a vizsgált commitig követi a Git-előzményeket és titoktalálat esetén szintén blokkol. A feltöltött Gitleaks-jelentés csak a találatok azonosításához szükséges metaadatokat tartalmazza. [Trivy image vizsgálat](https://trivy.dev/docs/latest/guide/references/configuration/cli/trivy_image/) · [Gitleaks](https://github.com/gitleaks/gitleaks)

A `publish` job csak a `main` ágra érkező push után és sikeres ellenőrzésekkel fut. A GitHub Actions rövid életű `GITHUB_TOKEN` tokenjével tölti fel a tesztelt `linux/amd64` image-et a GHCR-be, a teljes commitazonosítóval címkézve. A registry által visszaadott digest a futás összefoglalójában és a `release.json` fájlban szerepel. [GitHub Container Registry](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)

| CI-artifact | Tartalom |
| --- | --- |
| `image-security-…` | `image.txt`, `trivy.json`, `trivy-gate.json` és `sbom.cdx.json` |
| `source-secrets-…` | `gitleaks.json`, a vizsgált commit és a titokkeresés eredménye |
| `release-metadata-…` | `release.json`, a commit, a címke, a digest és a teljes telepítési hivatkozás |

A GHCR új csomagja alapból privát. Az első publikálás után a csomag **Package settings → Change visibility** részében állítsd **Public** értékre a láthatóságot, majd futtasd újra a sikertelen `publish` jobot. A job üres Docker-konfigurációval ellenőrzi a digest nyilvános elérését. [Csomagláthatóság beállítása](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility)

A telepítéshez a CI-artifactból letöltött `release.json` fájl `image` mezőjét használd. A meglévő prod projekt kiadott image-re állításához futtasd a jelszó-előkészítést, majd az alábbi parancsokat. Az `APP_IMAGE` az API és a Worker közös image-hivatkozása.

```sh
IMAGE=$(python3 -c 'import json; print(json.load(open("release.json"))["image"])')
docker pull "$IMAGE"
APP_IMAGE="$IMAGE" docker compose -p kiadasor-prod --env-file deploy/prod.env up -d --wait --no-build
curl -fsS http://127.0.0.1:8002/health
```

## Az első fázis ellenőrzése

Üres adatbázissal induló dev és prod példányokon futtasd a `python3 tests/phase1_smoke.py` parancsot. A próba szintetikus adatokat ír devbe, újralétrehozza a dev konténereket a kötet megtartásával, és ellenőrzi a prod elkülönítését.

Az [AI-napló](AI.md) bemutatja, milyen kódot és dokumentációt készített a Codex, milyen megoldásokat választott, és mit ellenőrzött futtatással.

| Könyvtár | Tartalom |
| --- | --- |
| `src/` | FastAPI, webes felület, CSV-validálás és Worker |
| `samples/` | Szintetikus CSV-k |
| `deploy/` | Környezeti konfiguráció, séma és jelszó-előkészítés |
| `tests/` | Egységtesztek, HTTP-integrációs teszt és környezeti próba |
