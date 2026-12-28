# Documentation Technique : FFX PAL FR Undub 60 Hz (v1.1)

Ce document regroupe l'architecture interne, les patchs binaires et les notes techniques de la **version 1.1** du constructeur [ffx_undub_builder.py](../patch/builder/ffx_undub_builder.py), ainsi que des modes bonus inclus.

---

## A. Détection & Greffe des 148 Assets Japonais

Le constructeur fusionne à la volée les actifs de *Final Fantasy X* PAL FR (`SCES_504.91`) et NTSC-J (`SLPS_250.50`) :
* **53 paires de FMV (106 fichiers)** : chaque vidéo `.PSS` et son fichier compagnon de synchronisation (`08 10 13 16 1a 1b 1d 22`) sont extraits de l'ISO JP et insérés en remplacement des paires PAL FR.
* **41 banques de voix in-game (`VS`)** : greffe des banques de dialogues et combats (Tables 18 à 38 et 82 à 101).
* **7 204 fichiers français préservés** : textes, polices, scripts événementiels ATEL, ainsi que les Tables 15 et 16 qui garantissent la stabilité du pilote son IOP (`FR_IOPSOUND.IRX` v2.3.4). La Table 81 est maintenue vide (`flag = 2`) pour éviter tout décalage d'index.

---

## B. Reconstruction Complète de la Table 17 (`table17_patcher.py`)

La Table 17 stocke les descripteurs de clips vocaux (42 banques, 0 à 41) via [table17_patcher.py](../patch/tools/table17_patcher.py). L'exécutable EE `SCES_504.91` alloue dynamiquement `max(taille, 32 768)` octets et résout 100 % des pointeurs dynamiquement :
* Reconstruit l'intégralité des **42 banques (0 à 41)** avec les descripteurs et secteurs japonais exacts pour toutes les zones du jeu (au-delà de Luca jusqu'à la fin du jeu).
* Maintient la **Banque 21 vide (`n_sub = 0`)** afin de rester alignée avec la Table 81 absente en PAL FR.
* Recalcule tous les pointeurs `uint16` et aligne la taille finale (`25 384` octets) sur un multiple de 8 octets.

---

## C. Suite des 18 Patchs MIPS de l'Exécutable (`mips_patcher.py`)

Dans `SCES_504.91` (validé dynamiquement via les en-têtes `PT_LOAD`), 18 instructions sont patchées par [mips_patcher.py](../patch/tools/mips_patcher.py) pour adapter le moteur PAL au 60 Hz et aux médias NTSC :

1. **Mode vidéo 60 Hz (`0x1bdf8`)** : `sceGsResetGraph` forcé en mode NTSC (`2`) au lieu de PAL (`3`).
2. **Nombre de sous-flux audio FMV (`0x60894`)** : ramené de 3 (multi-canal PAL) à 2 (stéréo JP), éliminant le décalage de repères de lecture.
3. **Suppression du parasite audio ("tactac" à 160 ms)** :
   * Les FMV japonaises attendent un tampon de 25 600 octets (`0x6400`), alors que le code PAL allouait 30 720 octets (`0x7800`) et calculait le double-tampon via `mult $s3, 0x7800`.
   * Les 6 patchs alignent la taille de buffer et les pas de mémoire (*buffer stride*) sur `0x6400` (`0x5b934`, `0x5bad0`, `0x5baf0`, `0x5fc34`, `0x60afc`, `0x60b14`).
4. **Timing VSync & Fréquence (`0x5edec`, `0x59908`, `0x59968`)** : saut de la boucle d'attente 50 Hz et suppression de l'interpolation de trames $30/25$.
5. **Calibrage vertical GS NTSC (`0x1b62c`)** : fige l'offset d'affichage vertical GS à 14 scanlines NTSC (`0x0e`) au lieu de 52 (PAL), éliminant le débordement de mémoire lors du flou de l'Overdrive d'Auron.
6. **Horloge de jeu temps réel (`0x39ae0`)** : ajuste le plafond de trames à 60 frames (au lieu de 50) dans la routine du chronomètre de sauvegarde.
7. **Suppression des reliquats 50 Hz ATEL/voix (`0x2dce4`, `0x1d6bc0`)** : désactive la compensation PAL de `4.97` trames/s (`0x2d5ba0`) et son opcode ATEL (`0x12cca0`), éliminant l'avance progressive des sous-titres sur les longues cinématiques moteur.
8. **Cadence 60 Hz du pilote son IOP (`0x27038`)** : force `INIT SOUND` à envoyer le mode NTSC (`0`) à `FR_IOPSOUND.IRX` (120 ticks au lieu de 100), éliminant le retard de +20 % des bruitages séquencés (`SE`) face aux animations 60 Hz.
9. **Éradication du second détecteur PAL basé sur la langue (`0x10c830`, `0x1039bc`)** : force le drapeau de cadence `0x68f198` à `0` (30 fps NTSC) tout en préservant la langue FR (`0x68f190 = 3`) et ajuste la fenêtre `0x202984` de 25 à 30 fps, alignant les minuteries de dialogues/sous-titres et les chronomètres d'Overdrives sur le 60 Hz.

---

## D. Retiming ATEL `EV01` & Synchronisation Labiale JP (`ev01_retiming_patcher.py`, `ffx_lzss1.py`)

Intégré dans le pipeline principal en **v1.1** :
* **Synchronisation labiale native** : les animations faciales haute résolution (`.mgrp` / `.anm`) sont déjà identiques à 99,9 % entre PAL FR et NTSC-J. Le décalage observé à 60 Hz provenait des surcouches de vitesse PAL/EU injectées dans les scripts `EV01` via `setMotionSpeed2` (`0x5021`) et `setActorMotionSpeed` (`0x504C`).
* **Restauration sur 81 salles / 2 233 patchs** :
  * **Timings `WAIT`** : restauration des `wait(int)` modifiés aux valeurs JP, conversion des `wait(float)` (`5/6` PAL) aux valeurs entières JP, et neutralisation en `NOP×6` des `wait(>= 2)` insérés (tout en conservant les `wait(1)` correctifs de boucle).
  * **Vitesses motion / lip-sync (`0x5021` / `0x504C`)** : neutralisation en `NOP` des appels PAL insérés (`MSPEED2_F`, `MSPEED2(307)`, `ASPEED_F`, `ASPEED_I(256)`, `ASPEED_MUL`, `ASPEED_VAR`) et restauration des appels modifiés aux valeurs JP.
* **Recompression LZSS & intégrité** : chaque salle `EV01` patchée est recompressée via [ffx_lzss1.py](../patch/tools/ffx_lzss1.py) (glouton puis DP), vérifiée en round-trip en mémoire, alignée sur 8 octets et injectée directement dans le plan LBA sans altérer les textes français ni le contenu International.

---

## E. Recalcul LBA & Alignement Sectoriel Matériel (`lba_streamer.py`)

Via [lba_streamer.py](../patch/tools/lba_streamer.py) :
* La table d'indexation LBA (secteur 280, 32 secteurs, 16 384 entrées uint32) est recalculée séquentiellement à partir du secteur 345.
* Chaque fichier est aligné sur un multiple exact de 2 048 octets (`0x800`) avec bourrage nul (`0x00`) et encodage du champ `Padding_Div8`.
* Le descripteur de volume principal (PVD, secteur 16) est mis à jour avec le nombre exact de secteurs et les entrées ISO9660 visibles (`SCES_504.91`, `IOPRP234.IMG`, modules `.IRX`) sont vérifiées immuables.

---

## F. Comportement des Sous-Titres (Asservissement Audio `VOICE_END`)

Le timing de certains sous-titres (notamment le monologue intérieur d'ouverture lors de la marche de Tidus vers le stade et les répliques en plein combat) est asservi à la fin de la piste audio (`VOICE_END`). Comme certaines répliques japonaises courtes (ex. cris d'Auron en combat) ne durent qu'une fraction de seconde, le moteur efface immédiatement la boîte dès la fin de la piste pour préserver la fluidité du système de combat (CTB).

---

## G. Audit Overdrives & Compatibilité Émulation

L'audit comparatif binaire entre `SCES_504.91.patched` et `SLPS_250.50` confirme la parité logique, temporelle et GS sur les Overdrives :
* **Tidus (*Escrime*)** (`0x21afa8..0x21b538`), **Auron (*Arcanes*)** (`0x21aa50..0x21afb0`) et **Lulu (*Tentation*)** (`0x21b548..0x21bb80`) : logique, vitesses (`11..14` px/tick sur Tidus, largeur `258 px` dans `FILE_00237.bin`), durées et routines de rendu 2D identiques à `SLPS_250.50`.
* **Minuterie & Cadence** : le timer partagé `0x21a7e0` est calibré à `30.0f` via `PATCH_UI_PAL_TIMER_FLAG` (`0x20b830`), la boucle principale est cadencée par `0x2d3ff0(2)` (2 VBlanks = 30 fps en 60 Hz) et le GS est configuré en `512×416` avec `dy = 14`.
* **Android / Pilotes Turnip** : les saccades, frames manquantes et désynchronisations visuelles observées sur l'Overdrive de Tidus avec certaines versions intégrant les pilotes Turnip proviennent du rendu/frame pacing côté pilote et disparaissent sous **NetherSX2 2.2n** (sans pilotes Turnip intégrés).

---

## H. Bonus : Mode FR 60 Hz (Voix Anglaises) & `.pnach`

En complément de l'Undub JP 60 Hz (objectif principal v1.1), le projet fournit deux variantes utilisant **exclusivement les 8 patchs MIPS 60 Hz purs** (`MIPS_PATCHES_60HZ_ONLY` dans [mips_patcher.py](../patch/tools/mips_patcher.py)) à partir de la seule ISO PAL FR (`SCES_504.91`) :

* **8 patchs 60 Hz appliqués** (`32` octets) : `PATCH_STARTUP_VIDEOMODE` (`0x1bdf8`), `PATCH_GS_DISPLAY_Y_OFFSET` (`0x1b62c`), `PATCH_ENGINE_TIMER_60HZ` (`0x39ae0`), `PATCH_ATEL_VOICE_NTSC_MODE` (`0x2dce4`), `PATCH_VOICE_PAL_FRAME_COMP` (`0x1d6bc0`), `PATCH_IOPSOUND_NTSC_MODE` (`0x27038`), `PATCH_UI_PAL_TIMER_FLAG` (`0x10c830`), `PATCH_MSG_WINDOW_RATE_30FPS` (`0x1039bc`).
* **10 patchs FMV NTSC-J exclus** : les 10 correctifs de sous-flux audio (`3 → 2`), de tampons (`0x7800 → 0x6400`), de VSync NTSC FMV et de suppression d'échelle `30/25` restent aux valeurs PAL FR d'origine afin de préserver la lecture propre des 53 FMV PAL FR (3 flux audio, 25 fps).
* **Mode `--mode fr60hz`** (`stream_build_fr60hz_iso`) : produit `build/ffx_fr_60hz.iso` en streaming direct sans modifier la table LBA (`7 353` fichiers, taille identique à l'ISO source). SHA-256 de `SCES_504.91` patché : `711bb8998a548dcdb563cad529cfac11c092272c7ff3ec92e67fe10f7db8cc9e`.
* **Option `--pnach`** (`generate_fr60hz_pnach`) : génère `build/pnach/A39517AE.pnach` (CRC PCSX2 `A39517AE` calculé par XOR 32 bits little-endian sur `SCES_504.91`) avec les 8 directives `patch=1,EE,<vaddr>,word,<uint32>` pour PCSX2 et NetherSX2.

---

## I. Validation, Tests & Documents Associés

Pour vérifier l'intégrité de l'environnement de build (v1.1 Undub + retiming `EV01` + bonus FR 60 Hz et `.pnach`) :
```bash
python3 patch/test_builder.py
```
La suite valide les 18 patchs MIPS (`PT_LOAD` + SHA-256), la Table 17 complète (42 banques), le retiming ATEL `EV01` (81 salles / 2 233 patchs), la cartographie LBA (borne 22 bits, flags, ISO9660), l'audit intégral post-build Undub, ainsi que le profil FR 60 Hz (8 patchs) et le générateur `.pnach`.

Autres documents techniques :
* [RAPPORT_ETAT_DES_LIEUX.md](RAPPORT_ETAT_DES_LIEUX.md) : synthèse technique v1.1, tableau détaillé des 18 patchs MIPS et empreintes SHA-256.
* [MISSION.md](MISSION.md) : cahier des charges initial du projet (archive).
