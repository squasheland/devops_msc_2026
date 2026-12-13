# Kiadásőr

A Kiadásőr aszinkron CSV-importáló és kiadásösszesítő. A magyar nyelvű webes felületen feltölthetsz tranzakciófájlt, követheted a feldolgozást, és hónap szerint lekérheted a kiadásaidat.

## Beadási ellenőrzés – 2026. december 13.

A [`b9e4bc1` forrásverzió](https://github.com/squasheland/devops_msc_2026/commit/b9e4bc12ff61fff6a62bd62eb075f2a0c2246d8f) friss klónból, üres adatbázissal elindult. A [GitHub Actions futás](https://github.com/squasheland/devops_msc_2026/actions/runs/49147076082) mind a négy feladata sikerült. A Gitleaks nem talált titkot. A HTTP-teszt az importtól a hibás fájl javításáig ellenőrizte a teljes folyamatot.

| Értékelési terület | Ellenőrzött eredmény | Bizonyíték |
| --- | --- | --- |
| Architektúra | Az API a Worker kiesésekor is fogad importot. A PostgreSQL megőrzi a sort. | [Adatút](#az-adatok-útja) · [Worker-próba](evidence/2026-12-13/recovery.log) |
| Helyi környezet | A dev konténerek újralétrehozása után megmaradt 2500 Ft. Prodon 0 Ft és a dev feladatra HTTP 404 volt a válasz. | [Compose-próba](evidence/2026-12-13/compose.log) |
| Tesztek és CI | 34 egységteszt és 1 HTTP-integrációs teszt sikerült. A hibás sor után 2500 Ft, javítás után 3200 Ft volt az összeg. | [CI-napló](evidence/2026-12-13/ci.log) · [Teszteset](tests/e2e/test_import_workflow.py) |
| Kiadás és biztonság | 0 titoktalálat, 0 javítható HIGH vagy CRITICAL találat, 58 SBOM-összetevő. A digest alapján sikerült a névtelen letöltés. | [Gitleaks](evidence/2026-12-13/gitleaks.json) · [Trivy](evidence/2026-12-13/trivy.json) · [Kiadási szűrés](evidence/2026-12-13/trivy-gate.json) · [SBOM](evidence/2026-12-13/sbom.cdx.json) · [Kiadás](evidence/2026-12-13/release.json) |
| Telepítés és visszaállítás | A prod A → B → A váltásakor megmaradt a kötet és a 2500 Ft-os összeg. | [Verziók és HTTP-válaszok](evidence/2026-12-13/gitops.log) |
| CD/GitOps | A Gitben rögzített digestet az ütemezett telepítő alkalmazta. Az API és a Worker verziója mindkét környezetben egyezett. | [Telepítő](deploy/reconcile.py) · [Cron-napló](evidence/2026-12-13/ansible.log) |
| IaC és konfiguráció | Az Ansible második futása változatlan bemenettel `changed=0` és `failed=0` eredményt adott. | [Playbook](deploy/ansible/site.yml) · [Két futás](evidence/2026-12-13/ansible.log) |
| Megfigyelhetőség | 10 perc alatt 120 kérésből 120 zárult 5xx nélkül. A 100%-os SLI elérte a 99%-os célt. | [PromQL és naplók](evidence/2026-12-13/slo.log) · [Grafana](evidence/phase6-2026-12-13-grafana.png) |
| Helyreállítás | A várakozó feladatok száma 0 → 5 → 0 volt. Mind az öt import befejeződött. A visszaállított adatok egyeztek a mentés előttiekkel. | [Mérések](evidence/2026-12-13/recovery.log) · [Grafana](evidence/phase7-2026-12-13-grafana.png) |
| AI-támogatás | A napló összekapcsolja a döntéseket a tesztekkel és a mért eredményekkel. | [AI-napló](AI.md) |

A kiadási jelentések a `b9e4bc1` image-hez tartoznak. A teljes Trivy-vizsgálat a `pip` csomagnál öt MEDIUM és egy LOW találatot jelzett. A két mentett Trivy-jelentésből a `Metadata.ImageConfig` mezőt hagytuk el, mert a Gitleaks az alapimage nyilvános GPG-ujjlenyomatát API-kulcsként jelölte. Az összes vizsgálati eredmény megmaradt.

A verzióváltási, SLO- és helyreállítási naplókban az adott méréshez tartozó commit vagy alapcommit szerepel. A Grafana-képek az eredeti méréseket mutatják. A helyreállítási napló végén a friss klónból végzett ismétlés is olvasható.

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

A legfeljebb 1 MiB-os fájlokhoz és az egyetlen feldolgozóhoz elegendő a PostgreSQL feladatsora. Így a fájl befogadásához és a feladat létrehozásához egyetlen tranzakció elég. Az egygépes telepítésnél a Compose kezeli a konténereket, hálózatokat és köteteket. Az Ansible a gazdagépen készíti elő a klónt, a jelszófájlokat és az ütemezést.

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

## Helyi fejlesztés fájlfigyeléssel

Futtasd a fenti jelszó-előkészítést, majd indítsd el a dev példányt a fejlesztői Compose-kiegészítéssel. A fájlfigyeléshez Docker Compose 2.32.0 vagy újabb szükséges. A helyi fejlesztői konfiguráció és a GitOps dev telepítés ugyanazt a Compose-projektet használja, ezért a fájlfigyeléshez szüneteltesd a dev automatikus telepítését.

```sh
docker compose -f compose.yaml -f deploy/compose.dev.yaml \
    -p kiadasor-dev --env-file deploy/dev.env up --build -d --wait
```

A fejlesztői fájlfigyelést külön terminálban indíthatod el.

```sh
docker compose -f compose.yaml -f deploy/compose.dev.yaml \
    -p kiadasor-dev --env-file deploy/dev.env watch --no-up
```

A böngésző a HTML-, CSS- és JavaScript-fájlok mentésekor automatikusan frissíti a fejlesztői oldalt. A fájlfigyelő Python-módosításkor újraindítja az API-t és a Workert, a `requirements.txt` vagy a `Dockerfile` változásakor pedig újraépíti őket. A `Ctrl+C` leállítja a fájlfigyelőt, a konténerek tovább futnak. [Docker Compose Watch](https://docs.docker.com/compose/how-tos/file-watch/)

| Projekt | Webes felület | Swagger UI | Adatbáziskötet |
| --- | --- | --- | --- |
| `kiadasor-dev` | [127.0.0.1:8001](http://127.0.0.1:8001/) | [127.0.0.1:8001/docs](http://127.0.0.1:8001/docs) | `kiadasor-dev_database` |
| `kiadasor-prod` | [127.0.0.1:8002](http://127.0.0.1:8002/) | [127.0.0.1:8002/docs](http://127.0.0.1:8002/docs) | `kiadasor-prod_database` |

A két Compose-projekt saját hálózatot és PostgreSQL adatbázist kap. A PostgreSQL-t csak a saját projekt belső hálózatához csatlakozó konténerek érik el. A helyi dev API és Worker csak olvasható csatoláson keresztül éri el a forrásfájlokat.

Az első fázis helyi elkülönítési próbájához a prod példány is indítható helyben épített image-dzsel, amíg az automatikus telepítés szünetel.

```sh
APP_IMAGE=kiadasor:0.1.0 docker compose -p kiadasor-prod --env-file deploy/prod.env up --build -d --wait
```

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

## Megfigyelhetőség Prometheusszal és Grafanával

A helyi megfigyelést a projekt gyökérkönyvtárából indíthatod. A Grafana első indítása néhány percig tarthat.

```sh
sh deploy/init-secrets.sh
API_PORT=8003 APP_IMAGE=kiadasor:observability \
docker compose --env-file /dev/null -f compose.yaml -f deploy/compose.observability.yaml \
    -p kiadasor-observe up --build -d --wait --wait-timeout 510
```

| Szolgáltatás | Helyi cím |
| --- | --- |
| API-metrikák | [127.0.0.1:8003/metrics](http://127.0.0.1:8003/metrics) |
| Prometheus | [127.0.0.1:9090](http://127.0.0.1:9090/) |
| Grafana-dashboard | [127.0.0.1:3000](http://127.0.0.1:3000/d/kiadasor-api/) |

A Grafana bejelentkezés nélkül megnyitható. A dashboard az üzleti kérések számát, az 5xx hibaarányt, a p95 válaszidőt és az importfeladatok állapotonkénti számát mutatja.

Az SLI az 5xx nélkül kiszolgált üzleti API-kérések aránya. A `/health` és a `/metrics` kimarad a mérésből. Az SLO legalább 99% tíz perc alatt, legalább 100 kérésből. A próba előtt várd meg, amíg a Prometheus eléri az API-t. A mérés közben csak a teszt küldjön üzleti kéréseket erre a példányra. A `202` a befogadást jelzi, a feldolgozás eredményét a feladat végállapota igazolja.

```sh
python3 tests/phase6_slo.py --api http://127.0.0.1:8003
docker compose --env-file /dev/null -f compose.yaml -f deploy/compose.observability.yaml -p kiadasor-observe down
```

## DevSecOps és konténerkiadás

A Trivy a tesztelt image-ről teljes JSON-jelentést és CycloneDX SBOM-ot készít. A javítással rendelkező `HIGH` vagy `CRITICAL` találat az alapimage rendszercsomagjai és a Python-függőségek esetében is blokkolja a kiadást. A Gitleaks a vizsgált commitig követi a Git-előzményeket és titoktalálat esetén szintén blokkol. A feltöltött Gitleaks-jelentés csak a találatok azonosításához szükséges metaadatokat tartalmazza. [Trivy image vizsgálat](https://trivy.dev/docs/latest/guide/references/configuration/cli/trivy_image/) · [Gitleaks](https://github.com/gitleaks/gitleaks)

A `publish` job csak a `main` ágra érkező push után és sikeres ellenőrzésekkel fut. A GitHub Actions rövid életű `GITHUB_TOKEN` tokenjével tölti fel a tesztelt `linux/amd64` image-et a GHCR-be, a teljes commitazonosítóval címkézve. Ha a registry `unknown blob` vagy `blob unknown` hibát ad, a job ugyanazzal az image-el legfeljebb kétszer újrapróbálkozik. A `verify_release` job egy külön runneren, hitelesítés nélkül tölti le az image-et a registry által visszaadott digest alapján. Sikeres letöltés után a digest a futás összefoglalójában és a `release.json` fájlban is szerepel. [GitHub Container Registry](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)

| CI-artifact | Tartalom |
| --- | --- |
| `image-security-…` | `image.txt`, `trivy.json`, `trivy-gate.json` és `sbom.cdx.json` |
| `source-secrets-…` | `gitleaks.json`, a vizsgált commit és a titokkeresés eredménye |
| `release-metadata-…` | `release.json`, a commit, a címke, a digest és a teljes telepítési hivatkozás |


## Automatikus telepítés Gitből Ansible-lel

A telepítéshez Ubuntu 24.04 vagy újabb (WSL2 alatt is), Docker Engine 24.0 vagy újabb és Docker Compose 2.32 vagy újabb kell. A klón gyökérkönyvtárából futtasd az alábbi parancsokat a Dockerhez hozzáférő felhasználóval. Meglévő adatbáziskötetek átvételekor helyezd az eredeti jelszófájlokat a `deploy/secrets/` könyvtárba.

```sh
sudo apt install git openssl cron python3-venv
sudo service cron start
python3 -m venv "$HOME/.venvs/kiadasor-ansible"
"$HOME/.venvs/kiadasor-ansible/bin/python" -m pip install ansible-core==2.19.10
"$HOME/.venvs/kiadasor-ansible/bin/ansible-playbook" -i localhost, deploy/ansible/site.yml
```

A playbook percenkénti telepítést ütemez a dev és a prod környezethez. Az eredmény a `~/.local/share/kiadasor/reconcile.log` fájlban követhető.

A telepítő a külön klónban lekéri az `origin/main` állapotát, ellenőrzi a Compose-konfigurációt és a rögzített digestet, majd építés nélkül elindítja a szolgáltatásokat. Az API verzióját a `/health` válaszából olvassa ki. A Worker konténerében ellenőrzi a verziót és a feldolgozáshoz szükséges adatbáziszárat. Hibánál a következő ciklus újra próbálkozik.

A [dev konfiguráció](deploy/dev.env) a B kiadást (`860ae6b`), a [prod konfiguráció](deploy/prod.env) az A kiadást (`0d92f44`) rögzíti. A próba során előbb a dev digestje változott (`00d29ff`), majd a prodé (`1fcab21`). A prod módosítását a `8bf6662` revert vonta vissza. A két kiadás azonos sémát használ, ezért az alkalmazás visszaállításához elegendő volt a korábbi digest. A CI új image-et publikál, a környezetek verzióját a Gitben tárolt digest módosítása váltja át.

## Worker-kiesés és PostgreSQL-visszaállítás

A próba saját dev projektet, külön klónt és helyben épített image-et használ. A GitOps-próba régebbi kiadásai még nem tartalmazzák a szükséges metrikákat. A következő parancsokat a forrásklón gyökeréből, egy új terminálban futtasd. A `kiadasor-recovery-dev` projektnév legyen szabad.

```sh
set -e
DEMO=$(mktemp -d)
git clone --no-local . "$DEMO/deploy"
sh "$DEMO/deploy/deploy/init-secrets.sh"
export APP_IMAGE=kiadasor:recovery API_PORT=18071 PROMETHEUS_PORT=19097 GRAFANA_PORT=13007
demo() {
    docker compose -p kiadasor-recovery-dev --env-file "$DEMO/deploy/deploy/dev.env" \
        -f "$DEMO/deploy/compose.yaml" -f "$DEMO/deploy/deploy/compose.observability.yaml" "$@"
}
demo up --build -d --wait --wait-timeout 510
python3 -u tests/phase7_recovery.py "$DEMO/deploy" --project-prefix kiadasor-recovery \
    --backup-dir "$DEMO/backups"
demo down
unset APP_IMAGE API_PORT PROMETHEUS_PORT GRAFANA_PORT
```

A próba a Worker leállítása előtt zárolja a dev telepítést. Az újraindítás után öt új tételt és 500 Ft növekményt vár. Az ismételt feltöltés nem növelheti az összeget. A `pg_dump` mentés a `$DEMO/backups` könyvtárba kerül. A `pg_restore` külön üres adatbázisba tölt, majd a teszt összeveti a tételszámokat, a decemberi összeget és az öt feladat állapotát. A mentés után történt változások ebből a mentésből nem nyerhetők vissza.

A `demo down` megtartja a próba köteteit. Ha új, üres próbát szeretnél, ugyanabban a terminálban a `demo down -v` törli ennek a tesztprojektnek a köteteit.

[Mérési napló](evidence/2026-12-13/recovery.log) · [Grafana-képernyőkép](evidence/phase7-2026-12-13-grafana.png)

## Az első fázis ellenőrzése

Üres adatbázissal induló dev és prod példányokon futtasd a `python3 tests/phase1_smoke.py` parancsot. A próba szintetikus adatokat ír devbe, újralétrehozza a dev konténereket a kötet megtartásával, és ellenőrzi a prod elkülönítését.

Az [AI-napló](AI.md) bemutatja, milyen kódot és dokumentációt készített a Codex, milyen megoldásokat választott, és mit ellenőrzött futtatással.

| Könyvtár | Tartalom |
| --- | --- |
| `src/` | FastAPI, webes felület, CSV-validálás és Worker |
| `samples/` | Szintetikus CSV-k |
| `deploy/` | Környezeti konfiguráció, séma, jelszó-előkészítés és Ansible-playbook |
| `tests/` | Egységtesztek, HTTP-integrációs teszt és környezeti próba |
| `evidence/` | CI-eredmények, kiadási jelentések, mérési naplók és Grafana-képek |
