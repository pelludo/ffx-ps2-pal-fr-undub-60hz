# État des Lieux & Bilan Complet : FFX PAL FR Undub 60 Hz (v1.1)

**Version :** 1.1  
**Livrable principal v1.1 :** `build/ffx_fr_undub_60hz.iso` (18 patchs MIPS + Table 17 complète + retiming ATEL `EV01` / lip-sync JP)  
**Bonus :** `build/ffx_fr_60hz.iso` (`--mode fr60hz`, voix anglaises) & `build/pnach/A39517AE.pnach` (`--pnach`)  
**Base du projet :** *Final Fantasy X* PAL FR (`SCES-50491` / `SCES_504.91`)  
**Donneurs d'actifs :** *Final Fantasy X* NTSC-J Originale (`SLPS-25050` / `SLPS_250.50`)

---

## 1. Synthèse Exécutive (Version 1.1)

Le projet **FFX PAL FR Undub 60 Hz** intègre désormais l'ensemble des optimisations et correctifs structurels :
1. **Démarrage & Stabilité Matérielle :** Boot immédiat sur console et PCSX2, aucun écran noir (pilotes sonores IOP 2.3.4 préservés via les Tables 15 & 16 FR, Table 81 vide préservée).
2. **Vitesse 60 Hz NTSC & Horloge :**
   - Vitesse nominale fluide sans accélération anormale via `sceGsResetGraph` (`0x1bdf8`).
   - Calibrage exact du chronomètre de temps de jeu (`0x39ae0`) à 60 frames par seconde réelle (élimination de la dérive de +20 % sur la sauvegarde).
3. **Résolution du Bug Graphique de l'Overdrive d'Auron :**
   - Calibrage de l'offset vertical GS à 14 scanlines NTSC (`0x1b62c`) au lieu de 52 scanlines PAL, éliminant le débordement d'eDRAM lors du flou de mouvement (*motion blur*) et de la vague de distorsion (*heat haze*).
4. **Cinématiques FMV Japonaises Intégrales (les 53 paires = 106 fichiers) :**
   - 100 % des cinématiques proviennent de la version japonaise, y compris le Blitzball (Paire 00).
   - Zéro parasite audio ("tactac") grâce à la réduction du nombre de sous-flux (3 -> 2) et à l'alignement des pas de mémoire tampon sur 25 600 octets (`0x6400`).
5. **Voix Japonaises In-Game (41 banques `VS` + Table 17 complète) :**
   - Table 17 intégralement reconstruite sur les **42 banques (0 à 41)** avec Banque 21 vide (Table 81 absente en PAL FR), couvrant 100 % du jeu au-delà de Luca.
   - Attribution des voix vérifiée (Tidus parle avec sa voix japonaise adulte après les autographes, secteur 99).
6. **Synchronisation des Sous-Titres en Cinématiques Moteur (60 Hz) :**
   - Suppression des reliquats 50 Hz PAL dans `0x12cca0` (`0x02dce4`) et `0x2d5ba0` (`0x1d6bc0`, compensation `4.97` fps) pour éliminer l'avance progressive des sous-titres face aux voix japonaises.
   - Le timing de certaines répliques courtes (combat / narration) reste naturellement asservi à `VOICE_END`.
7. **Retiming ATEL `EV01` & Synchronisation Labiale JP (v1.1) :**
   - Restauration des timings `WAIT` et neutralisation/restauration des surcouches de vitesse PAL/EU (`setMotionSpeed2` `0x5021`, `setActorMotionSpeed` `0x504C`) sur **81 salles `EV01`** (**2 233 patchs**), avec recompression LZSS vérifiée en round-trip.
8. **Localisation Française Intégrale :**
   - 100 % des textes, menus, descriptions, compétences, sous-titres, polices accentuées et contenu International préservés sans aucune altération.
9. **Intégrité LBA et ISO :**
   - 7 353 fichiers alignés sur des secteurs de 2 048 octets, table LBA au secteur 280 recalculée, audit bit-à-bit certifié conforme (`PASSED`).

---

## 2. Tableau Récapitulatif de la Suite des 18 Patchs MIPS (v1.1)

| ID Patch | Offset Fichier | Adresse MIPS | Avant (PAL) | Après (NTSC) | Rôle Technique |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **PATCH_STARTUP_VIDEOMODE** | `0x1bdf8` | `0x11adf8` | `03 00 10 24` | `02 00 10 24` | Force `sceGsResetGraph` en mode NTSC (2) au démarrage |
| **PATCH_FMV_AUDIO_STREAM_COUNT** | `0x60894` | `0x15f894` | `03 00 0a 24` | `02 00 0a 24` | Fixe le nombre de sous-flux audio entrelacés à 2 (stéréo JP) |
| **PATCH_FMV_NO_FRAME_SCALE_1** | `0x59908` | `0x158908` | `04 00 40 14` | `00 00 00 00` | Supprime la conversion d'échelle de trames 30/25 (routine 1) |
| **PATCH_FMV_NO_FRAME_SCALE_2** | `0x59968` | `0x158968` | `04 00 40 14` | `00 00 00 00` | Supprime la conversion d'échelle de trames 30/25 (routine 2) |
| **PATCH_FMV_VSYNC_NTSC** | `0x5edec` | `0x15ddec` | `0d 00 40 10` | `0d 00 00 10` | Branchement direct NTSC 60 Hz, contournant l'attente VSync 50 Hz |
| **PATCH_FMV_BUFFER_SIZE_NTSC** | `0x60afc` | `0x15fafc` | `04 00 40 14` | `00 00 00 00` | Empêche le chargement de `0x7800` dans struct `0x758`, maintient `0x6400` |
| **PATCH_FMV_BUFFER_SIZE_FALLBACK** | `0x60b14` | `0x15fb14` | `00 78 04 24` | `00 64 04 24` | Sécurise le fallback PAL à `0x6400` (25 600 octets) |
| **PATCH_FMV_BUFFER_STRIDE_1** | `0x5b934` | `0x15a934` | `00 78 03 24` | `00 64 03 24` | Fixe le pas de double-tampon à `0x6400` dans la routine stride 1 |
| **PATCH_FMV_BUFFER_STRIDE_2** | `0x5bad0` | `0x15aad0` | `00 78 10 24` | `00 64 10 24` | Fixe le buffer size à `0x6400` dans le registre `$s0` (stride 2) |
| **PATCH_FMV_BUFFER_STRIDE_3** | `0x5baf0` | `0x15aaf0` | `00 78 10 24` | `00 64 10 24` | Fixe le multiplicateur `mult $s3, $s0` à `0x6400` (stride 3) |
| **PATCH_FMV_BUFFER_STRIDE_4** | `0x5fc34` | `0x15ec34` | `00 78 04 24` | `00 64 04 24` | Fixe le multiplicateur `mult $s2, $a0` à `0x6400` (stride 4) |
| **PATCH_GS_DISPLAY_Y_OFFSET** | `0x1b62c` | `0x11a62c` | `0a 88 c2 00` | `00 00 00 00` | Fige l'offset vertical GS à 14 scanlines NTSC, supprimant les artéfacts d'Overdrive |
| **PATCH_ENGINE_TIMER_60HZ** | `0x39ae0` | `0x138ae0` | `0b 20 a2 00` | `00 00 00 00` | Maintient le plafond à 60 frames pour le chronomètre de sauvegarde temps réel |
| **PATCH_ATEL_VOICE_NTSC_MODE** | `0x2dce4` | `0x12cce4` | `02 00 40 10` | `02 00 00 10` | Désactive la compensation de trames PAL dans l'opcode ATEL `0x12cca0` |
| **PATCH_VOICE_PAL_FRAME_COMP** | `0x1d6bc0` | `0x2d5bc0` | `26 00 40 10` | `26 00 00 10` | Désactive l'ajout de compensation PAL `4.97` fps sur la durée audio ADPCM (`0x2d5ba0`) |
| **PATCH_IOPSOUND_NTSC_MODE** | `0x27038` | `0x126038` | `05 00 60 10` | `05 00 00 10` | Force `INIT SOUND` à envoyer NTSC (`0`) à `FR_IOPSOUND.IRX` (cadence `SE` 120 ticks = 60 Hz) |
| **PATCH_UI_PAL_TIMER_FLAG** | `0x10c830` | `0x20b830` | `01 00 02 24` | `00 00 02 24` | Force le drapeau `0x68f198` à `0` (NTSC 30 fps) en gardant langue FR (`0x68f190=3`) |
| **PATCH_MSG_WINDOW_RATE_30FPS** | `0x1039bc` | `0x2029bc` | `19 00 02 24` | `1e 00 02 24` | Passe la cadence de la fenêtre de dialogue `0x202984` de 25 à 30 fps |

---

## 3. Métriques et Certification du Livrable (v1.1)

- **Livrable principal (Undub JP 60 Hz + retiming `EV01`) :** `build/ffx_fr_undub_60hz.iso`
- **Secteurs LBA :** 2 247 791 secteurs de 2 048 octets (~4,287 Go)
- **SHA-256 de l'exécutable patché (18 patchs) :** `a71ba8d83c8c942d4be05a069f4d6ccc6c3eccae3f43f6f9115ea012253678f4`
- **SHA-256 de la Table 17 reconstruite :** `0c4e3f36729162d4242256ef6a5951731a02daf79c6a077d46d4bdff638cd5e5`
- **Retiming ATEL `EV01` :** 81 salles patchées / 2 233 patchs (`WAIT` + vitesses motion/lip-sync JP)
- **Total fichiers LBA :** 7 353 fichiers (aucun décalage, Table 81 vide préservée)
- **Total assets JP greffés :** 148 assets vérifiés bit-à-bit (106 fichiers FMV JP + Table 17 patchée + 41 banques de voix in-game JP)
- **Bonus (FR 60 Hz voix anglaises) :** `build/ffx_fr_60hz.iso` (8 patchs MIPS, SHA-256 ELF `711bb8998a548dcdb563cad529cfac11c092272c7ff3ec92e67fe10f7db8cc9e`) et `build/pnach/A39517AE.pnach` (CRC PCSX2 `A39517AE`)
- **Audit de conformité :** `python3 patch/test_builder.py` (`PASSED`)
