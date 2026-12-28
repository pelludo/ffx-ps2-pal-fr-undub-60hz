# Builds expérimentales isolées — Retiming ATEL `EV01` & Lip-Sync JP

Ce répertoire est **strictement isolé** du pipeline principal (`patch/tools/`, `patch/builder/`, `tools/`) et ne modifie jamais l'ISO stable Build 11 ([build/ffx_fr_undub_60hz.iso](../../build/ffx_fr_undub_60hz.iso)).

## Contexte technique vérifié sur la synchronisation labiale

- Les animations faciales haute résolution des cinématiques (`.mgrp` / `.anm` dans la plage LBA `11647..16113`) sont **déjà identiques à 99,9 %** entre l'ISO PAL FR et l'ISO NTSC-J : le lip-sync natif japonais est déjà présent.
- Les syscalls ATEL `0x0256` et `0x0257` sont des drapeaux de fenêtre de sous-titres (`0x28($v0) = 0x8000 / 0`), et non des commandes de lip-sync ; ils ne sont pas modifiés.
- Le décalage labial/d'animation observé à 60 Hz provenait en réalité des **surcouches de vitesse PAL/EU** injectées dans les scripts `EV01` via `setMotionSpeed2` (`0x5021`) et `setActorMotionSpeed` (`0x504C`) — majoritairement `307.2` (`1,20x`) et des accélérations (`1,10x` à `1,70x`) adaptées au doublage anglais / 50 Hz.

## 1. Build globale tous événements (`all_events_timing_patch.py`)

Restaure les timings ATEL japonais et supprime/restaure les surcouches de vitesse PAL/EU sur l'ensemble des salles `EV01` concernées (sans toucher aux textes FR ni au contenu International) :

- **Timings `wait` :** `wait(int)` modifiés restaurés aux valeurs JP, `wait(float)` (`5/6` PAL) convertis aux valeurs entières JP, `wait(>= 2)` insérés neutralisés en `NOP×6` (les `wait(1)` correctifs de boucle sont conservés).
- **Vitesses motion / lip-sync (`0x5021` / `0x504C`) :** neutralisation en `NOP` des appels insérés (`MSPEED2_F`, `MSPEED2(307)`, `ASPEED_F`, `ASPEED_I(256)`, `ASPEED_MUL`, `ASPEED_VAR`) et restauration des appels modifiés (`rep_mspeed2_f`, `rep_aspeed_f`) aux valeurs JP — les `MSPEED2(256)` autonomes (correctifs) sont conservés.

```bash
python3 patch/experimental/all_events_timing_patch.py
```

Produit [build/ffx_fr_undub_60hz_exp_all_events.iso](../../build/ffx_fr_undub_60hz_exp_all_events.iso) et le rapport [work/reports/exp_all_events_retiming.json](../../work/reports/exp_all_events_retiming.json).

## 2. Build ciblée `cdsp0000` (`cdsp0000_timing_patch.py`)

Test initial isolé uniquement sur la scène du pont du bateau Al Bhed (`cdsp0000`, table LBA `1791`, **53 patchs**).

```bash
python3 patch/experimental/cdsp0000_timing_patch.py
```

Produit [build/ffx_fr_undub_60hz_exp_cdsp0000.iso](../../build/ffx_fr_undub_60hz_exp_cdsp0000.iso).
