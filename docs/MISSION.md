# MISSION : Final Fantasy X (PS2) - Build PAL FR Undub 60 Hz Natif

> [!NOTE]
> **Archive historique (cahier des charges initial)** — Ce document décrit les hypothèses de départ du projet (avant découverte des identifiants exacts `SCES_504.91`, `SLPS_250.50` et des 53 FMV). Pour l'état final certifié **v1.1**, consultez [TECHNICAL.md](TECHNICAL.md) et [RAPPORT_ETAT_DES_LIEUX.md](RAPPORT_ETAT_DES_LIEUX.md).

## 1. Contexte et Objectif Global
L'objectif de ce projet est de construire une image disque PlayStation 2 hybride et 100 % autonome de *Final Fantasy X* (`build/ffx_fr_undub_60hz.iso`) en utilisant comme base l'édition européenne française (`SCES-50492`) et en y greffant les actifs audio/vidéo ainsi que la logique d'affichage de l'édition japonaise *International* (`SLPS-25088`).

**Pourquoi partir de la base PAL FR (`SCES-50492`) :**
La version européenne intègre déjà 100 % du contenu de l'édition *International* (Sphérier Expert, Chimères Purgatrices, Der Richter) ainsi que toute la localisation française (menus, dialogues, polices accentuées et boîtes de texte calibrées au caractère près). Greffer l'audio japonais, les vidéos et le 60 Hz dans la structure française est beaucoup plus fiable que d'injecter le script français dans l'ISO japonaise.

**Livrable final attendu dans `build/` :**
Une image `ffx_fr_undub_60hz.iso` parfaitement alignée sur des secteurs de 2 048 octets (`0x800`), prête à tourner sans aucun fichier `.pnach` externe sur émulateur (NetherSX2, PCSX2) comme sur console réelle, comprenant :
* Textes, menus, polices et sous-titres 100 % en français.
* Voix japonaises durant les phases d'exploration, de dialogues et de combats.
* Les 49 cinématiques précalculées (FMV) japonaises accompagnées de leurs fichiers compagnons d'indexation.
* L'exécutable `SCES_504.92` patché en dur pour :
  1. Gérer les **2 sous-flux audio** des FMV japonaises (au lieu des 3 sous-flux européens).
  2. Démarrer nativement en **60 Hz NTSC** avec un cadrage vertical plein écran propre (448 lignes) et un timing moteur synchronisé.
  3. Intégrer la nouvelle table d'indexation LBA recalculée.

---

## 2. Architecture du Workspace
```text
ffx_undub_project/
├── MISSION.md               # Ce fichier de spécifications et consignes
├── inputs/                  # LECTURE SEULE (Ne jamais modifier ces fichiers)
│   ├── ffx_pal_fr.iso       # ISO source PAL Français (SCES-50492)
│   └── ffx_ntsc_jp.iso      # ISO source NTSC-J International (SLPS-25088)
├── tools/                   # Scripts Python modulaires créés par l'agent
├── work/                    # Espace temporaire de travail (~20 Go requis)
│   ├── elf/                 # Exécutables SCES_504.92 et SLPS_250.88 extraits
│   ├── extracted_fr/        # ~7 300 fichiers extraits de l'ISO FR
│   ├── extracted_jp/        # ~7 300 fichiers extraits de l'ISO JP
│   └── reports/             # Journaux d'audit JSON (tables LBA, diff, patchs)
└── build/                   # Sortie finale (ffx_fr_undub_60hz.iso)
```

---

## 3. Mises en Garde Critiques et Garde-Fous (À LIRE ABSOLUMENT)

1. **Interdiction d'utiliser une extraction ISO9660 standard :**
   Monter les fichiers `.iso` ou les extraire via un outil classique (`7z`, `isoinfo`, `pycdlib`) ne renvoie qu'environ 4 Mo de fichiers d'amorçage (`SYSTEM.CNF`, l'exécutable ELF et les modules `IOPRP`). Les 4,5 Go de données (~7 300 fichiers) sont stockés sous forme de secteurs bruts cachés en dehors du système de fichiers ISO9660 et indexés à partir du **secteur 280** (`0x8C000`). Toute lecture et reconstruction doit opérer au niveau des secteurs bruts de l'image disque.
2. **Protection absolue des fichiers sources :**
   Les images situées dans `inputs/` ne doivent jamais être ouvertes en écriture. Utiliser exclusivement le mode lecture binaire (`"rb"`).
3. **Piège de la table LBA dupliquée :**
   En plus de la table située au secteur 280 (`0x8C000`) de l'ISO, les jeux Square Enix sur PS2 compilent fréquemment une copie miroir de la table LBA (ou une table de tailles de fichiers) directement à l'intérieur de l'exécutable principal (`SCES_504.92`). L'agent doit impérativement rechercher la séquence binaire du secteur 280 dans `SCES_504.92` dès l'Étape 1 : Si une table miroir existe dans l'ELF, il faudra mettre à jour les deux emplacements lors de la reconstruction, sous peine de crash immédiat au démarrage.
4. **Interdiction de remplacer une vidéo `.PSS` seule :**
   Dans *Final Fantasy X*, chaque cinématique fonctionne en couple indissociable (`Fichier Compagnon` à l'index `N` + `Archive Vidéo .PSS` à l'index `N+1`). Remplacer uniquement le fichier vidéo `.PSS` par la version japonaise en laissant le fichier compagnon français provoque des gels d'image, des boucles infinies et un crash à la fin de la vidéo. Les deux fichiers doivent toujours être remplacés en paire.
5. **Piège des sous-flux audio FMV (3 contre 2) :**
   Les cinématiques européennes utilisent 3 sous-flux audio entrelacés, tandis que les cinématiques japonaises n'en utilisent que 2. Sans modification de la constante d'allocation audio dans `SCES_504.92`, toutes les cinématiques souffriront de claquements sonores et de bégaiements.
6. **Interdiction des patchs 60 Hz génériques à l'aveugle :**
   Ne jamais se contenter de remplacer l'argument PAL (`0x03`) par NTSC (`0x02`) dans l'appel `sceGsResetGraph`. Sur *Final Fantasy X*, un patch générique décentre l'image vers le bas, conserve des bordures incohérentes et fausse les timers internes. Le passage en 60 Hz doit être établi par comparaison directe (diff MIPS) entre `SCES_504.92` et `SLPS_250.88`.
7. **Alignement matériel PS2 strict :**
   Chaque fichier réinjecté dans l'ISO doit obligatoirement démarrer sur un multiple exact de `2048` octets (`0x800`). Le bourrage de fin de fichier (*padding*) doit être complété par des octets nuls (`0x00`) de sorte que la taille du bourrage soit un multiple de 8 octets compatible avec le champ `Padding_Div8`.
8. **Points d'arrêt et validation par étape :**
   Ne jamais lancer la génération finale d'une ISO de 4,5 Go sans avoir validé les rapports JSON des étapes précédentes. Si une hypothèse binaire ne correspond pas aux données réelles observées dans les fichiers, l'agent doit s'arrêter, documenter l'écart dans `work/reports/` et demander confirmation.

---

## 4. Spécifications Techniques Détaillées (hypothèse)

### A. Décodage de la Table LBA au Secteur 280 (`0x8C000`)
* **Taille d'un secteur :** `2048` octets (`0x800`).
* **Offset de départ de la table LBA :** `280 * 2048 = 573440` (`0x8C000`).
* **Structure d'une entrée (Entier 32 bits Little Endian `uint32`) :**
  * **Bits 0 à 19 (`entry & 0xFFFFF`) :** `Start_Sector` (numéro du secteur de départ). L'adresse physique dans l'ISO est `Start_Sector * 2048`.
  * **Bits 20 à 23 (`(entry >> 20) & 0xF`) :** `Flags` (`0x0` : Fichier non compressé, `0x4` : Fichier compressé, `0x8` : Entrée vide/nulle).
  * **Bits 24 à 31 (`(entry >> 24) & 0xFF`) :** `Padding_Div8` (nombre d'octets de bourrage à la fin du dernier secteur du fichier, divisé par 8). Le bourrage réel vaut `Padding_Div8 * 8` octets.
* **Formule de calcul de la taille exacte du fichier `i` :**
  1. Trouver l'entrée valide suivante `j` (où `Start_Sector[j] > Start_Sector[i]`).
  2. `Total_Allocated_Bytes = (Start_Sector[j] - Start_Sector[i]) * 2048`
  3. `Actual_File_Size = Total_Allocated_Bytes - (Padding_Div8[i] * 8)`

### B. Loi de Décalage des 49 Paires de Cinématiques (`+64`)
Les fichiers vidéo `.PSS` sont identifiables par leur en-tête MPEG-2 Program Stream (`00 00 01 BA`).
* Dans l'arbre des ~7 300 fichiers extraits, chaque cinématique occupe deux tiroirs consécutifs :
  * `Index_FR` : Fichier compagnon (table de découpage et synchronisation du flux).
  * `Index_FR + 1` : Fichier vidéo `.PSS`.
* **Règle empirique absolue :** Sur l'ISO japonaise (`SLPS-25088`), chacune des 49 paires de cinématiques est décalée exactement de **+64 index** par rapport à l'ISO française (`SCES-50492`) :
  * `Index_Compagnon_JP = Index_Compagnon_FR + 64`
  * `Index_Video_JP = Index_Video_FR + 64`
* **Couple témoin pour validation unitaire :** La cinématique d'ouverture correspond au couple `7239` (compagnon) + `7240` (vidéo `.PSS`) sur l'ISO française, et au couple `7303` (compagnon) + `7304` (vidéo `.PSS`) sur l'ISO japonaise.

### C. Conversion d'Adresses ELF et Patchs Binaires (`SCES_504.92`)
Pour modifier l'exécutable en dur :
* **Conversion RAM vers Offset ELF :** Lire les *Program Headers* (`PT_LOAD`) de l'ELF 32-bit MIPS. Pour toute adresse virtuelle en mémoire Emotion Engine (`vaddr`), l'offset physique dans le fichier ELF est :
  `file_offset = vaddr - segment.p_vaddr + segment.p_offset`
* **Patch 1 (Audio FMV 3 vers 2 sous-flux) :** Comparer les routines d'initialisation du démultiplexeur MPEG/SPU2 entre `SCES_504.92` et `SLPS_250.88`. Localiser le paramètre fixant à `3` le nombre de sous-flux audio entrelacés sur la version PAL et le remplacer par `2`.
* **Patch 2 (60 Hz NTSC Natif et Cadrage) :** Comparer les appels `sceGsResetGraph`, `sceGsPutDispEnv` et `sceGsPutDrawEnv` ainsi que les diviseurs temporels de la boucle principale entre les deux exécutables. Appliquer dans `SCES_504.92` le mode NTSC 60 Hz, la hauteur d'affichage NTSC (448 lignes) avec les offsets de centrage vertical japonais, et la cadence moteur 60 Hz afin d'éviter toute saccade ou bande noire.

---

## 5. Plan d'Exécution Séquentiel pour l'Agent

### Étape 1 : Inspection LBA, Recherche de Miroir et Extraction (`tools/01_lba_inspect_and_extract.py`)
1. Extraire les fichiers du système ISO9660 visible (dont `SCES_504.92` et `SLPS_250.88`) dans `work/elf/`.
2. Lire le secteur 280 (`0x8C000`) des deux ISO, décoder toutes les entrées LBA 32 bits et vérifier si la table LBA (ou une table de tailles) est également présente à l'intérieur de `SCES_504.92` et `SLPS_250.88`.
3. Exporter la cartographie complète dans `work/reports/lba_map_fr.json` et `work/reports/lba_map_jp.json` (incluant index, secteur de départ, taille réelle, flags, padding et offset de l'éventuelle table miroir dans l'ELF).
4. Extraire l'intégralité des ~7 300 fichiers dans `work/extracted_fr/` et `work/extracted_jp/` sous la forme `FILE_00000.bin` à `FILE_073xx.bin`.
* **Point d'arrêt 1 :** Vérifier que le couple témoin `7239/7240` (FR) et `7303/7304` (JP) est bien extrait et que `7240` / `7304` commencent tous deux par `00 00 01 BA`.

### Étape 2 : Audit des Signatures et Greffe des Assets (`tools/02_asset_swapper.py`)
1. Scanner tous les fichiers extraits pour dresser la liste exacte des 49 fichiers `.PSS` côté FR et côté JP, et confirmer mathématiquement la loi `Index_JP = Index_FR + 64` sur les 49 paires (`compagnon + vidéo`).
2. Identifier les banques de fichiers audio contenant les doublages *in-game* (voix d'exploration et de combat) en analysant les signatures binaires audio PS2 (en-têtes SPU2/VAG/ADPCM et structures de conteneurs audio FFX) et la correspondance d'index entre FR et JP.
3. Préparer la liste de substitution : Remplacer dans le plan d'assemblage français les 49 paires de FMV et les banques de voix par les fichiers japonais correspondants, en veillant à ne toucher à aucun fichier de texte, de police ou d'interface français.
4. Sauvegarder le manifeste complet des remplacements dans `work/reports/swapped_assets.json` (avec index source FR, index source JP, taille FR, taille JP et type d'asset).

### Étape 3 : Désassemblage MIPS et Patch de l'ELF (`tools/03_patch_elf.py`)
1. Parser `work/elf/SCES_504.92` et `work/elf/SLPS_250.88` à l'aide de `pyelftools` et `capstone` (mode MIPS32/MIPS64 + extensions Emotion Engine si nécessaire).
2. Localiser par corrélation de fonctions entre les deux binaires :
   * L'adresse exacte gérant le nombre de sous-flux audio FMV (`3` en PAL contre `2` en NTSC-J).
   * Les adresses gérant l'initialisation vidéo (`sceGsResetGraph`, `Display Environment`) et la cadence 50/60 Hz.
3. Générer `work/elf/SCES_504.92.patched` intégrant le passage à 2 sous-flux audio et le mode 60 Hz NTSC plein écran natif.
4. Documenter chaque modification (adresse RAM, offset fichier ELF, octets d'origine, octets patchés et désassemblage MIPS avant/après) dans `work/reports/elf_patches.json`.

### Étape 4 : Recalcul LBA et Reconstruction de l'ISO (`tools/04_iso_rebuilder.py`)
1. Copier l'en-tête et la structure système de base de `inputs/ffx_pal_fr.iso` vers `build/ffx_fr_undub_60hz.iso` jusqu'au premier secteur de données de la table LBA.
2. Écrire séquentiellement chaque fichier (fichiers français conservés + actifs japonais greffés) en respectant l'alignement strict sur `2048` octets :
   * Calculer le nouveau `Start_Sector`.
   * Ajouter le bourrage `0x00` en fin de fichier (arrondi au multiple de 8 octets permettant d'atteindre la fin du secteur de 2048 octets, ou ajouter un secteur si le reste n'est pas alignable sur 8 octets selon la convention observée à l'Étape 1).
   * Calculer `Padding_Div8 = Padding_Bytes // 8` et conserver le nibble `Flags` d'origine.
   * Encoder la nouvelle entrée 32 bits : `new_entry = (Padding_Div8 << 24) | (Flags << 20) | Start_Sector`.
3. Écrire la nouvelle table LBA au secteur 280 (`0x8C000`) de l'ISO ET mettre à jour la copie miroir dans `SCES_504.92.patched` (si identifiée à l'Étape 1) avant d'injecter l'exécutable patché à son secteur LBA exact dans le système de fichiers ISO9660.

### Étape 5 : Vérification d'Intégrité Post-Build (`tools/05_verify_build.py`)
1. Relire `build/ffx_fr_undub_60hz.iso` de bout en bout avec le parseur de l'Étape 1 pour vérifier qu'il n'existe aucun chevauchement de secteurs, aucun débordement hors de l'image et aucune incohérence entre le secteur 280 et l'ELF.
2. Calculer le hash SHA-256 des index `7239` et `7240` extraits de la nouvelle ISO et vérifier qu'ils sont bit à bit identiques aux index `7303` et `7304` de l'ISO japonaise source.
3. Générer le rapport final `work/reports/build_verification.json` confirmant que l'ISO est prête à être lancée.