# AGENTS.md — Instructions pour les Agents IA

Ce dépôt contient le constructeur Python **FFX PAL FR Undub 60 Hz (v1.0)**, qui génère une image ISO PS2 autonome en fusionnant localement *Final Fantasy X* PAL FR (`SCES-50491` / `SCES_504.91`) et NTSC-J (`SLPS-25050` / `SLPS_250.50`), ainsi que les bonus **FR 60 Hz (voix anglaises)** (`--mode fr60hz` et `build/pnach/A39517AE.pnach`).

---

## Architecture du Dépôt

* `patch/builder/ffx_undub_builder.py` : point d'entrée principal (build en streaming direct + option `--verify`).
* `patch/tools/` : modules cœur du constructeur (Python standard uniquement, aucune dépendance tierce) :
  * `mips_patcher.py` : application et validation `PT_LOAD` / SHA-256 des 18 patchs MIPS sur `SCES_504.91`.
  * `table17_patcher.py` : reconstruction complète de la Table 17 (42 banques vocales `0..41`).
  * `lba_streamer.py` : recalcul séquentiel LBA, alignement sectoriel `2 048` octets et mise à jour PVD ISO9660.
* `patch/test_builder.py` : suite de tests automatisés du builder.
* `patch/experimental/` : scripts expérimentaux (retiming ATEL `EV01` / lip-sync JP). **Strictement isolé** du pipeline principal.
* `tools/` : scripts historiques d'inspection, d'extraction et d'audit.
* `docs/` : documentation technique (`TECHNICAL.md`, `RAPPORT_ETAT_DES_LIEUX.md`, `MISSION.md`).
* `README.md` : documentation **strictement destinée à l'utilisateur final**.

---

## Commandes Clés

* **Construire et vérifier l'ISO finale v1.0 (Undub JP 60 Hz)** :
  ```bash
  python3 patch/builder/ffx_undub_builder.py --verify
  ```
* **Bonus — Construire l'ISO FR 60 Hz (voix anglaises) ou générer le `.pnach`** :
  ```bash
  python3 patch/builder/ffx_undub_builder.py --mode fr60hz --verify
  python3 patch/builder/ffx_undub_builder.py --pnach
  ```
* **Exécuter la suite de tests** :
  ```bash
  python3 patch/test_builder.py
  ```

---

## Invariants Critiques (Ne Pas Casser)

1. **Suite des 18 patchs MIPS (`patch/tools/mips_patcher.py`)** :
   * Valide dynamiquement les correspondances `vaddr -> file_offset` via `PT_LOAD` et vérifie le SHA-256 attendu de `SCES_504.91.patched` (`a71ba8d83c8c942d4be05a069f4d6ccc6c3eccae3f43f6f9115ea012253678f4`).
2. **Intégrité audio & tables LBA** :
   * Conserver les **Tables 15 et 16 en FR** (stabilité du pilote IOP `FR_IOPSOUND.IRX` v2.3.4).
   * Maintenir la **Table 81 vide (`flag = 2`)** pour préserver l'indexation des **7 353 fichiers LBA**.
   * Reconstruire la **Table 17** sur 42 banques avec la **Banque 21 vide (`n_sub = 0`)**, taille finale `25 384` octets (SHA-256 `0c4e3f36729162d4242256ef6a5951731a02daf79c6a077d46d4bdff638cd5e5`).
3. **Alignement ISO9660** :
   * Tout fichier écrit dans l'ISO doit être aligné sur des secteurs de `2 048` octets (`0x800`).
4. **Isolation expérimentale** :
   * Ne jamais modifier le pipeline principal depuis `patch/experimental/` sans demande explicite.

---

## Conventions de Documentation

* **`README.md` (racine)** : destiné exclusivement à l'utilisateur final (but du script, résumé fonctionnel sans jargon MIPS/LBA/offsets, guide d'utilisation, avertissements et compatibilité).
* **`docs/`** : toute la documentation technique (`TECHNICAL.md`, `RAPPORT_ETAT_DES_LIEUX.md`, `MISSION.md`).
* Ne pas créer de doublons de `README.md` dans `patch/`.
