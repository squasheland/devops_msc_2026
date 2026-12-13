# AI-használati napló

## 2026. december 12. – Importálás és Compose

A felhasználó kérésére a Codex (GPT-6.3 Astra) megírta a FastAPI-végpontokat, a CSV-feldolgozó Workert, a PostgreSQL-sémát és a Docker Compose-konfigurációt. A Codex készítette a szintetikus CSV-mintákat, a README-t és a helyi ellenőrző szkriptet is.

A működést a felhasználó is ellenőrizte. A naplóban szereplő Docker Compose-próbát a Codex futtatta egy ideiglenes Git-klónból. A táblázat a Codex által választott megoldásokat és a futás során kapott eredményeket mutatja.

| Feladat | A Codex által választott megoldás | Mit igazolt a próba? |
| --- | --- | --- |
| CSV-ellenőrzés és mentés | A Worker először memóriában ellenőrzi a teljes fájlt. Érvényes fájlnál a tételeket és a `COMPLETED` állapotot közös adatbázis-tranzakcióban menti. | A második adatsor hibája miatt a feladat `FAILED` lett. A hibaüzenet a fájl 3. sorát jelölte meg, a decemberi összeg pedig 2500 Ft maradt. A javított fájlból két tétel került be, az összeg 3200 Ft lett. |
| Félbeszakadt import helyreállítása | A Worker PostgreSQL-munkamenetzárat szerez, majd visszateszi a félbemaradt feladatokat a sorba. A zárral megvárja az előző Worker-munkamenet lezárását. | Leállított Worker mellett a feltöltést az API befogadta. A próba egy félbemaradt foglalást szimulált, amelyet az újraindított Worker feldolgozott és mindhárom tételt mentette. |
| A dev és a prod elkülönítése | A `deploy/init-secrets.sh` környezetenként külön véletlen jelszót készít. A Compose a PostgreSQL-t a saját projekt belső hálózatához csatlakoztatja. | A dev konténerek újralétrehozása után devben 2500 Ft, prodon 0 Ft volt a decemberi összeg. A dev feladatazonosítója prodon `404` választ adott. |

A próba megismételhető a [helyi ellenőrző szkripttel](tests/phase1_smoke.py).

## 2026. december 12. – Automatizált tesztek

A felhasználó egységteszteket kért a CSV-validáláshoz és a havi összesítéshez, valamint HTTP-integrációs tesztet az ismételt feltöltéshez, a hónaphatárokhoz és a hibás import javításához. A GPT-6.2 Sol elkészítette a kért teszteket.

A felhasználó átnézte a teszteket, és kérte, hogy a CSV-tesztekben külön függvény állítsa össze a tesztfájl tartalmát. A GPT-6.2 Sol bevezette a `csv_content()` függvényt, így a tesztesetekben közvetlenül látszanak az ellenőrzött adatsorok.

## 2026. december 12. – DevSecOps és kiadási artifactok

A felhasználó a közös API- és Worker-image Trivy-vizsgálatát, CycloneDX SBOM-ját, a forráskód titokkeresését és a főági GHCR-kiadást kérte commitazonosítós címkével és digest szerinti telepítéssel. A GPT-6.2 Sol úgy bővítette a CI-t, hogy ugyanazt az image-et tesztelje, vizsgálja és publikálja. Az eredeti megoldás a Trivy által jelzett javítható találatok miatt a Debian-csomagokat is frissítette az image építésekor. [CI-workflow](.github/workflows/tests.yml)

A felhasználó utólag kérte a Debian-csomagfrissítés eltávolítását és a hivatalos Python 3.12.16 / Alpine 3.25 alapimage használatát. Az erre épített alkalmazás-image átment a HTTP-integrációs teszten. A Trivy 0 javítható HIGH vagy CRITICAL találatot jelzett, a CycloneDX SBOM pedig 57 összetevőt tartalmazott. [Dockerfile](Dockerfile)

## 2026. december 12. – GitOps és visszaállítás

A Codex (GPT-6.2 Sol) külön telepítési klónt és környezetenkénti GHCR-digestet használt a kívánt állapot rögzítésére. A telepítő a futó konténerek image-azonosítóját is ellenőrzi, és az API válaszából, illetve a Worker aktuális indulási naplójából kiolvasott verziókat összeveti az image címkéjén szereplő commitazonosítóval. [Telepítőszkript](deploy/reconcile.py)

## 2026. december 13. – IaC és konfigurációkezelés Ansible-lel

A felhasználó az alábbiak megvalósítását kérte: Ubuntu vagy WSL gazdagép előfeltétele, a külön telepítési klón és a mentési könyvtár előkészítése, a meglévő adatbázis-jelszófájlok megőrzése, a percenkénti futtatásra és az idempotencia ellenőrzése.

A Codex (GPT-6.2 Sol) localhost Ansible-playbookot készített. A telepítő a Dockerhez már hozzáférő felhasználó crontabjából fut. A playbook a meglévő jelszófájlt megtartja, és csak hiányzó fájlt vesz át vagy hoz létre egy privát könyvtárban. Meglévő adatbáziskötethez az eredeti jelszófájlt kéri. A WSL-es cron indítása és a futtatás lépései a README-be kerültek. [Ansible-playbook](deploy/ansible/site.yml) · [Futtatás](README.md#automatikus-telepítés-gitből-ansible-lel)

## 2026. december 13. – Megfigyelhetőség

A Codex (GPT-6.2 Sol) az útvonalsablon és a válaszkód alapján címkézte a HTTP-számlálót. Az SLI két előre inicializált számlálóját a Prometheus már forgalom előtt gyűjti, így az első 5xx is mérhető. Az API közvetlenül a PostgreSQL-ből olvassa a feladatszámot, a JSON-naplók a `job_id` alapján kapcsolhatók össze. [Metrikák](src/kiadasor/observability.py) · [Tesztek](tests/unit/test_metrics.py)


