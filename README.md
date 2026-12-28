# Final Fantasy X (PS2) — Patch PAL FR Undub 60 Hz (v1.1)

Outil communautaire légal permettant de générer une image disque PS2 hybride à partir de vos propres jeux originaux : **textes complets en français**, **voix japonaises intégrales** et **jeu en 60 Hz fluide**.

---

## 1. But du Script

Sur PlayStation 2, la version européenne française (`SCES-50491`) contient l'ensemble du contenu additionnel (Sphérier Expert, Chimères Purgatrices) et la traduction française officielle, mais tourne en 50 Hz (plus lent, bandes noires) avec le doublage anglais.

Ce script fusionne localement vos deux jeux originaux pour combiner le meilleur des deux versions, sans distribuer aucun fichier sous copyright.

---

## 2. Ce Qui a Été Fait

L'ISO générée intègre automatiquement les améliorations suivantes :
* **100 % Textes en français** : menus, objets, compétences, dialogues et sous-titres officiels intégralement conservés.
* **100 % Voix japonaises** : doublage japonais original pour les dialogues en jeu, les combats et les 53 cinématiques précalculées.
* **Passage complet en 60 Hz** : vitesse normale d'origine (au lieu du 50 Hz ralenti), affichage plein écran sans bandes noires, horloge de sauvegarde exacte et sous-titres synchronisés avec les voix japonaises.
* **Synchronisation labiale & timing des scènes (v1.1)** : restauration des cadences d'animation et des pauses de dialogue japonaises d'origine sur l'ensemble des scènes en temps réel (suppression des accélérations PAL/anglaises), sans toucher aux textes français ni au contenu additionnel.
* **Image disque autonome** : aucun fichier `.pnach` ou code externe requis. L'ISO fonctionne directement sur console réelle (OPL via HDD/MX4SIO/SMB) ainsi que sur émulateur (PCSX2, NetherSX2).

---

## 3. Comment Utiliser le Script

### Prérequis
* **Python 3.8+** (aucune installation supplémentaire requise).
* **Vos deux ISOs personnelles légales** :
  1. *Final Fantasy X* — Version européenne française (`SCES-50491`)
  2. *Final Fantasy X* — Version japonaise d'origine (`SLPS-25050`)

### Lancement
Indiquez le chemin de vos deux ISOs en ligne de commande :

```bash
python3 patch/builder/ffx_undub_builder.py \
    --fr chemin/vers/fx_pal_fr.iso \
    --jp chemin/vers/fx_ntsc_jp.iso \
    --out ffx_fr_undub_60hz.iso \
    --verify
```

*Astuce : si vos fichiers s'appellent `fx_pal_fr.iso` et `fx_ntsc_jp.iso` dans le dossier courant ou dans `inputs/`, lancez simplement :*
```bash
python3 patch/builder/ffx_undub_builder.py --verify
```

La génération dure moins de 10 secondes et s'effectue directement sans créer de fichiers temporaires volumineux (seuls les ~4,3 Go de l'ISO finale sont écrits dans `build/ffx_fr_undub_60hz.iso`).

---

## 4. Bonus : Version FR 60 Hz (voix anglaises d'origine)

Si vous souhaitez profiter de la version française en **60 Hz fluide et plein écran** tout en conservant les **voix anglaises d'origine** (sans avoir besoin de l'ISO japonaise), deux options bonus sont incluses :

### Option A — Générer une ISO autonome (PS2 réelle & émulateurs)
Une seule ISO source (`fx_pal_fr.iso`) suffit :
```bash
python3 patch/builder/ffx_undub_builder.py --mode fr60hz --verify
```
L'image générée (`build/ffx_fr_60hz.iso`) fonctionne directement sur console réelle (OPL) et sur émulateur sans configuration supplémentaire.

### Option B — Utiliser le fichier `.pnach` (PCSX2 / NetherSX2, sans dupliquer l'ISO)
Si vous jouez uniquement sur émulateur, vous pouvez générer un fichier de patch léger de 8 lignes à appliquer directement sur votre ISO PAL FR d'origine :
```bash
python3 patch/builder/ffx_undub_builder.py --pnach
```
Copiez ensuite le fichier généré `build/pnach/A39517AE.pnach` dans le dossier `cheats` de PCSX2 ou NetherSX2 et activez les cheats pour le jeu.

> **Note sur les cinématiques précalculées (CGI) en mode FR 60 Hz (ISO ou `.pnach`) :**
> Les 53 cinématiques précalculées restent celles de la version européenne PAL d'origine (voix anglaises, encodées à 25 images/seconde).
> * **Audio & sous-titres** : aucun parasite sonore ni décalage, les voix anglaises et les sous-titres français restent correctement synchronisés.
> * **Fluidité vidéo** : comme une vidéo 25 images/seconde est affichée sur un signal 60 Hz, de très légères micro-saccades (*pulldown*) peuvent être perceptibles sur certains mouvements de caméra lents, contrairement à la version principale **Undub** qui utilise les cinématiques japonaises natives à 30 images/seconde.

---

## 5. Avertissements & Compatibilité

* **Légalité** : ce projet ne contient aucun fichier du jeu. Vous devez obligatoirement fournir vos propres copies légales.
* **Android / Pilotes Turnip** : sur Android (NetherSX2 / PCSX2), les builds utilisant les **pilotes graphiques Turnip** peuvent provoquer des problèmes de synchronisation et de fluidité sur les éléments rapides en 60 Hz (par exemple un mouvement erratique ou désynchronisé du curseur sur l'Overdrive *Escrime* de Tidus). En cas de souci sur Android, utilisez **NetherSX2 (ex. 2.2n sans pilotes Turnip intégrés)** avec le pilote graphique système standard.
* **Sous-titres courts en combat / narration** : certaines répliques japonaises étant plus brèves que les répliques anglaises (notamment les cris en combat), leurs sous-titres s'effacent naturellement dès que la voix se termine afin de ne pas ralentir les combats.

---

## Documentation Technique

Les détails techniques (patchs binaires, reconstruction des tables vocales, cartographie LBA et rapports d'audit) sont regroupés dans [docs/TECHNICAL.md](docs/TECHNICAL.md) et [docs/RAPPORT_ETAT_DES_LIEUX.md](docs/RAPPORT_ETAT_DES_LIEUX.md).
