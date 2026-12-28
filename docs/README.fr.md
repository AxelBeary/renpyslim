# RenPySlim

> La boîte à outils tout-en-un pour alléger et empaqueter les ressources de tes jeux Ren'Py

**🌐 Langue :** [简体中文](../README.md) | [English](README.en.md) | [Русский](README.ru.md) | [Español](README.es.md) | [Português (BR)](README.pt.md) | [Türkçe](README.tr.md) | [Deutsch](README.de.md) | **Français**

**Licence : [AGPL-3.0](../LICENSE)** · Les mentions des tiers sont dans [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)

> Ce projet est façonné en profondeur par l'IA : nous te conseillons de vérifier le code avant de l'utiliser. Le développeur décline toute responsabilité pour les conséquences d'une mauvaise utilisation. **Tes données n'ont pas de prix !**

---

## Qu'est-ce que c'est

RenPySlim aide les créateurs de jeux Ren'Py à **réduire la taille** de leurs œuvres, à les **ranger**, et à les **préparer pour la publication** — tout est pris en charge de bout en bout :

- **Analyser** — détecte les ressources trop volumineuses et produit un rapport de taille / problèmes / recommandations
- **Compresser** — allégement complet des images, de l'audio, de la vidéo et des polices, avec réécriture automatique des références dans les scripts ;
  le réglage par défaut privilégie la qualité (q95, quasi sans perte) et l'optimisation parallèle exploite automatiquement tous les cœurs du processeur
- **Empaqueter** — génère des paquets de publication PC / Mac / Android via le SDK officiel
- **Optimiser sans packager** — si tu veux seulement alléger pour l'instant, sans créer d'installeur, l'empaquetage via le SDK est sauté ; tu pourras packager plus tard quand tu veux
- **Alléger un jeu déjà prêt** — allège en toute sécurité un jeu déjà empaqueté (dossier ou zip/7z/rar), entrée directe, sortie directe
- **Alléger un APK** — les paquets Android aussi peuvent être allégés : images converties en WebP, audio converti en OGG (remappage à l'exécution, sans toucher aux références), re-signature automatique
- **Pré-analyse d'APK** — choisis un paquet et obtiens aussitôt un bilan en lecture seule : nombre d'assets optimisables,
  deux économies estimées (réglage par défaut et allègement maximal), état de la signature et reconnaissance de la structure Ren'Py ;
  consulte d'abord le rapport, puis décide comment lancer — sans modifier un seul octet du paquet d'origine
- **Déverrouillage par décompilation** (expérimental) — pour un jeu sans code source, l'outil intégré unrpyc permet de retrouver les scripts ;
  les images et l'audio à l'intérieur des archives peuvent aussi être convertis, puis tout est reconditionné à l'identique dans les archives RPA

Le tout accompagné d'un bilan de santé du projet en quatre volets : détection des ressources inutilisées,
nettoyage des fichiers superflus avant empaquetage, détection des doublons,
rapport des caractères manquants dans les polices — et après chaque optimisation, le lint officiel
est lancé automatiquement pour vérifier le résultat.

**Sûr par défaut** : toutes les opérations passent d'abord par une copie de travail, les originaux ne sont jamais touchés ;
« si ce n'est pas plus petit, on ne remplace pas » ;
une ressource dont la référence est introuvable n'est jamais renommée ; chaque exécution produit un rapport d'analyse et une liste des modifications.

## Démarrage rapide

**Utilisateur classique** : rends-toi sur [Releases](https://github.com/AxelBeary/renpyslim/releases),
télécharge `RenPySlim.exe`, lance-le d'un double-clic — ton navigateur ouvre automatiquement la page de l'outil.

**Développeur** :

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
python main.py            # lance l'interface graphique
```

## Interface graphique (recommandée)

L'interface utilise une barre latérale et propose **中文 / English / Русский / Español / Português (BR) / Türkçe / Deutsch / Français** ainsi que
**deux thèmes, clair et sombre** (le changement se fait en haut à droite ; sans choix manuel,
elle suit la langue du navigateur et l'apparence du système, et ton choix est mémorisé).
Quatre points d'entrée : **Super empaqueteur / Allègement de jeu prêt / Allègement d'APK / Allègement de polices**.

### Parcours guidé en quatre étapes

1. Indique le chemin (ou clique sur « Parcourir les archives / Parcourir les dossiers » pour ouvrir une boîte de sélection), puis clique sur « Scanner et analyser » → consulte le rapport d'analyse
2. Coche les optimisations que tu veux effectuer et choisis le niveau de compression
3. Clique sur « Lancer l'exécution » → suis en direct la barre de progression et les journaux
4. À la fin, récupère le résultat optimisé / les paquets de publication officiels

Sur la page APK aussi, tu peux d'abord cliquer sur « Scanner et analyser » : un tableau des entrées en lecture seule
indique les assets optimisables et les deux économies estimées ; tu ne lances l'allègement qu'après confirmation.
L'analyse elle-même n'extrait rien et ne touche pas au paquet d'origine.

### Opérations qui simplifient la vie

- **Glisse-dépose directement un zip / 7z / rar / APK / dossier sur l'icône de l'outil** : le champ se remplit tout seul et la fonction correspondante s'ouvre
- Si l'outil est déjà lancé et que tu déposes un nouveau fichier, il s'ouvre automatiquement dans un nouvel onglet, sans double lancement
- Les chemins déjà utilisés sont gardés dans « Récents » : un clic et c'est reparti

### Les quatre points d'entrée

- **Super empaqueteur** : indique le dossier du projet ; après optimisation, l'empaquetage se fait automatiquement via le SDK officiel (PC/Mac/Android).
  Tu peux cocher « Empaqueter les ressources dans une archive RPA » (canal officiel) ; tu peux aussi cocher « Optimiser seulement, sans packager »
  pour alléger sans produire d'installeur (pas besoin du SDK) — pour packager plus tard, décoche l'option et relance une exécution
- **Allègement de jeu prêt** : indique le dossier du jeu fini ou glisse directement une archive zip / 7z / rar
  (extraction automatique, puis ré-empaquetage automatique après allègement pour te livrer le résultat ; les archives protégées par mot de passe sont prises en charge) ; les archives RPA rencontrées sont automatiquement ouvertes, optimisées puis reconstruites ;
  si l'archive contient un APK, il est automatiquement transféré vers l'allègement d'APK sécurisé ; dans les options avancées, le commutateur expérimental
  « Décompiler les scripts pour déverrouiller la conversion de formats » permet même aux jeux sans code source de profiter de la conversion de formats
- **Allègement d'APK** : choisis un fichier .apk et c'est réglé en trois étapes (niveau / commutateur d'allègement maximal / choix de signature — trois options,
  par défaut une nouvelle clé est générée automatiquement), avec à la sortie un paquet allégé prêt à installer directement ;
  avant de lancer, tu peux d'abord cliquer sur « Scanner et analyser » pour voir le rapport
- **Allègement de polices** (outil indépendant) : aucun projet de jeu n'est nécessaire, il suffit de choisir une police + des sources de texte pour l'alléger ;
  les collections ttc/otc sont automatiquement découpées et produites séparément selon la graisse ; les originaux ne sont jamais écrasés, et la liste des caractères utilisés est fournie

### Images et vidéos

Pour un jeu déjà compilé, `--max-image-dim 1920` limite le grand côté des images éligibles à 1920 pixels, y compris dans les archives RPA. La valeur 0 désactive le redimensionnement. Certains fichiers peuvent grossir. `--videos` utilise FFmpeg et prend en charge les fichiers `.mkv`. Ces deux options ne s’appliquent pas aux APK. Conservez l’original et testez le lancement après `--remap`. La conversion remplace les images dans la copie produite. Les jeux qui lisent directement les données des images risquent de ne plus démarrer.

### Allègement des polices sensible aux langues

L'allègement des polices classe le texte du jeu par langue de traduction (dossier tl/) et travaille toujours
en mode «paquet multilingue» : les polices ne portent plus les glyphes de toutes les langues indistinctement.
Elles sont allégées en trois paliers : les polices des balises en ligne gardent exactement les caractères
affichés ; les polices référencées par certaines langues seulement (par ex. une police réservée au thaï) sont
limitées aux langues qu'elles servent ; en cas de doute, retour automatique au jeu de caractères complet :
aucun carré ne s'affichera jamais. Les alertes de caractères manquants sont vérifiées contre le jeu de
caractères réellement effectif de chaque police, pour que les jeux qui mélangent les polices par langue ne
soient plus noyés sous les fausses alertes.

Les polices d'icônes ne sont plus allégées par erreur : lors de l'analyse des chaînes `.rpy`, les
séquences d'échappement comme `\uf93f` sont restaurées et les points de code réservés aux icônes sont
conservés dans le jeu de caractères. Les polices d'icônes/symboles (table de glyphes dominée par des
points de code d'icônes, ou référencées principalement via la propriété `font` d'un displayable) sont
conservées intégralement et ne sont pas sous-ensemblées par défaut. Pour ignorer explicitement
l'allègement des polices, utilisez `--no-font-subset` ou ajoutez la police dans `exclude` de
`renpyslim.toml` (par exemple `exclude = ["fonts/tabler-icons.ttf"]`). Le champ `font_glyph_audit`
du résultat indique le nombre total de glyphes, de glyphes d'icônes et de zone privée avant et après ;
supprimer des points de code d'icônes ou réduire fortement les glyphes conservés déclenche un
avertissement, et les polices d'icônes ne reçoivent plus de faux avertissements sur des lettres/signes manquants.

### Garanties à l'exécution

- Tu peux cliquer à tout moment sur « Arrêter la tâche » pendant une exécution (ce qui est déjà terminé est conservé) ; en cas d'échec d'une tâche, un vidage de crash est automatiquement enregistré
- **Historique des tâches** : les tâches de l'interface et du CLI sont conservées sur disque (50 au maximum, la page de réglages en affiche 20 par défaut) ;
  après un redémarrage, tu sais encore ce qui a été fait, si c'est réussi et où sont les résultats. Les commandes de consultation comme `env` / `history`
  n'écrivent rien elles-mêmes. Seuls des résumés sont conservés, jamais les journaux complets ; les résumés peuvent contenir des chemins locaux —
  vérifie-les avant de partager captures d'écran ou fichiers
- **Actions sur les résultats et export** : la zone de résultats permet d'ouvrir le dossier de sortie, de montrer un fichier dans l'explorateur et de copier le chemin ;
  le rapport d'analyse s'exporte en JSON / CSV (l'export utilise toutes les données et n'est pas limité aux 300 lignes du tableau ;
  au-delà, le tableau signale explicitement « tronqué »)
- **Confirmation des actions risquées** : une fois « Modifier directement les fichiers originaux » coché, une boîte de confirmation s'affiche avant la soumission (focus par défaut sur Annuler)
- **Accessibilité** : navigation par boutons natifs, libellés aria et annonces d'état, focus clavier visible, respect du réglage système
  « réduire les animations » ; dans le thème clair, le contraste du texte a été renforcé selon les normes de lisibilité
- L'interface te signale quand une nouvelle version est disponible (comparaison avec GitHub Releases)
- Si FFmpeg / 7-Zip manque, l'interface t'indique précisément comment l'installer (commande winget ou adresse de téléchargement)
- Pour quitter : clic droit sur l'icône de la zone de notification en bas à droite → Quitter l'outil, ou le bouton « Quitter l'outil » en bas à gauche de la barre latérale
  (fermer la page du navigateur n'arrête pas l'outil)

## Mode sans interface (pour les scripts et l'automatisation, sortie JSON de bout en bout)

```
python cli.py env                                  # bilan de santé de l'environnement
python cli.py analyze <chemin ou .apk>             # analyser (.apk : pré-analyse en lecture seule automatique)
python cli.py optimize <chemin> --preset balanced  # optimiser (mode projet = optimiser sans packager)
python cli.py full <projet> --platforms pc,mac     # optimiser + empaqueter de bout en bout
python cli.py slimfont <police> <textes...>        # allègement de police autonome
python cli.py slimapk <apk> --remap --gen-key      # allègement d'APK (images→WebP/audio→OGG + re-signature)
python cli.py history --limit 20                   # consulter l'historique des tâches (--clear pour l'effacer)
```

> Assistants IA / scripts d'automatisation : lisez d'abord [AGENTS.md](../AGENTS.md) (règles de sécurité et dépannage inclus).

## Prérequis

| Dépendance | Utilisation | Remarques |
|---|---|---|
| Python 3.11+ | Version de l'interpréteur requise pour exécuter l'outil depuis le code source | Uniquement si tu l'exécutes depuis le code source ; l'exe publié embarque déjà son propre interpréteur, les utilisateurs classiques n'ont donc rien à installer (le minimum vient de la borne basse des dépendances, voir requirements.txt) |
| Ren'Py SDK | Empaquetage, compilation des scripts de remappage APK | En général détecté automatiquement ; si ce n'est pas le cas, indique-le dans « Paramètres » de l'interface |
| FFmpeg | Optimisation audio/vidéo | Installé dans le PATH ou dans le dossier bin à côté du programme, les deux fonctionnent |
| Java/JDK | Empaquetage Android, re-signature d'APK | Le premier empaquetage Android nécessite de terminer d'abord la configuration Android dans le lanceur Ren'Py |

Le service de l'interface écoute par défaut sur 127.0.0.1:52786 (un port peu courant) ; s'il est occupé,
il bascule automatiquement sur un port libre attribué par le système. Tu peux spécifier un autre port avec la variable d'environnement `RENPYTOOLS_PORT`.

## Aperçu des mécanismes de sécurité

| Mécanisme | Description |
|---|---|
| Copie de travail | Par défaut, on copie d'abord vers une copie avant d'opérer ; pas un octet de l'original n'est modifié |
| Vérification d'espace disque | Avant de copier la copie de travail, d'écrire la sauvegarde forcée et d'extraire/réécrire un APK, l'espace nécessaire est calculé (avec 10 % de marge) ; s'il manque, une erreur claire est renvoyée immédiatement |
| Validation des plateformes | Avant le pack, la liste des plateformes est validée (non vide et valide) ; en cas d'échec, aucun SDK n'est cherché, aucun dossier de travail n'est créé et aucune optimisation n'est lancée |
| Pré-analyse en lecture seule | La pré-analyse d'APK ne lit que la table des entrées ZIP : pas d'extraction, pas de dossier de travail, aucune modification du paquet d'origine |
| Sauvegarde obligatoire | Quand « Modifier directement les fichiers originaux » est coché, une archive de sauvegarde complète (sauvegardes de partie incluses) est créée d'abord |
| Pas plus petit, pas remplacé | Chaque optimiseur écrit d'abord un fichier temporaire et ne remplace que si la taille a réellement diminué |
| Verrouillage par référence | Une ressource introuvable par référence littérale dans les scripts est seulement compressée sur place, jamais renommée |
| Protection des dossiers du moteur | En mode jeu prêt/APK, renpy/, lib/ et assets/x-renpy/ ne sont jamais touchés |
| Marquer sans supprimer | Les fichiers soupçonnés d'être sans référence finissent seulement dans le rapport par défaut ; même avec l'option activée, ils sont déplacés en zone de quarantaine |
| Le nettoyage ne supprime que le reproductible | Cache/journaux/bytecode ; en mode modification directe des originaux, ces éléments sont automatiquement sautés pour protéger les sauvegardes de partie |
| Une image n'est jamais déclarée morte | Ren'Py charge automatiquement les images par nom de fichier : référence introuvable ne veut pas dire inutile |
| Protection contre les entrées malveillantes | Désérialisation de l'index des archives sur liste blanche ; assainissement des chemins des entrées d'archives (défense contre le zip-slip) |
| Ouverture/localisation sûres | Tous les chemins sont normalisés avant usage (les `..` sont résolus, seuls des chemins absolus locaux sont acceptés, UNC/partages réseau refusés) ; l'ouverture du dossier ou la sélection du fichier passe par l'API Shell du système (aucune ligne de commande concaténée), jamais par exécution du fichier |
| Confidentialité de l'historique | L'historique des tâches ne garde que des résumés et les chemins des résultats, jamais les journaux complets, et s'efface en un clic |
| Réservé au local | Le service n'écoute que sur 127.0.0.1 et vérifie la provenance des requêtes : aucun accès possible depuis l'extérieur |
| Jeton d'écriture | Un jeton de session est créé au démarrage (URL → sessionStorage → `X-RenPySlim-Token`) et exigé uniquement pour les écritures ; les autres processus de la machine ne peuvent pas se faire passer pour la page |
| Lint automatique après optimisation | Le vérificateur statique officiel est intégré au parcours ; le résultat est archivé dans validation.txt |
| Liste des modifications | Chaque exécution produit changelog.json, qui consigne chaque changement |

## Limites de sécurité

- Le service **n'écoute que sur 127.0.0.1** (l'adresse « machine locale uniquement ») : les autres appareils
  du réseau local ou d'Internet ne peuvent tout simplement pas établir de connexion. Aucune configuration de pare-feu n'est nécessaire, et il est déconseillé de l'exposer de quelque façon que ce soit ;
- L'outil ne propose pas, et ne proposera jamais, d'option « ouvrir l'accès réseau » ; si tu modifies le code source toi-même,
  il est **fortement déconseillé** de changer l'adresse d'écoute en 0.0.0.0 ou une adresse publique —
  l'interface n'a aucune authentification par connexion : l'exposer revient à confier la lecture et l'écriture des fichiers de ta machine à n'importe qui peut y accéder ;
- L'outil lui-même n'accède jamais à Internet de sa propre initiative, à une seule exception : « Vérifier les nouvelles versions »
  (comparaison avec GitHub Releases, ignorée silencieusement en cas d'échec, sans aucun impact sur les fonctionnalités).

## Tests

```
.venv\Scripts\python -m pytest tests -q
```

Couvrent la lecture/écriture des archives RPA (y compris les deux générations de format et le blocage des archives malveillantes),
la sécurité de la réécriture des références, la préservation des originaux par les optimiseurs de polices/images,
l'analyse rpyc, l'allègement d'APK (protection du moteur / retrait de la signature /
conversion des chemins préfixés par x- / génération de la clé), la pré-analyse d'APK en lecture seule,
l'historique des tâches (heartbeat / détection de processus / élagage / tolérance aux fichiers corrompus),
la validation préalable des plateformes de pack, la pré-vérification de l'espace disque, les journaux structurés code/params,
l'annulation et les vidages de crash, les valeurs sûres par défaut, la non-régression des correctifs d'audit,
les protections locales du backend et les actions sécurisées, la syntaxe des trois fichiers frontend
(avec Node installé, `node --check` s'exécute, sinon c'est sauté), l'intégrité des dictionnaires des huit langues de l'interface, ainsi que la cohérence entre la liste des dépendances et la liste gelée (requirements.txt et lock : les bornes basses ne divergent pas, le lock épingle des versions exactes, et aucune version touchée par une CVE connue ne revient en arrière).
Le nombre de tests n'est volontairement pas figé ici — seule fait foi le résultat de
collecte de `python -m pytest tests -q`.

## Développement

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt -r requirements-dev.txt pyinstaller
python main.py            # lance l'interface graphique
build_exe.bat             # reconditionne l'exe
```

**Mainteneurs/agents, lisez d'abord :**

- [docs/ARCHITECTURE.md](ARCHITECTURE.md) : plan de l'architecture, lignes rouges de sécurité, guide d'extension
- [docs/BACKLOG.md](BACKLOG.md) : archive des demandes et tâches à faire (les nouvelles demandes atterrissent d'abord ici)
- [docs/STATUS.md](STATUS.md) : état du passage de relais et résultats de tests réels

## Prise en charge multilingue / Localization

| Langue | Interface | Documentation | État |
|---|---|---|---|
| 简体中文 | ✅ par défaut | ✅ document original (chinois) | En ligne |
| English | ✅ | [README.en.md](README.en.md) | En ligne |
| Русский | ✅ | [README.ru.md](README.ru.md) | En ligne |
| Español | ✅ | [README.es.md](README.es.md) | En ligne |
| Português (BR) | ✅ | [README.pt.md](README.pt.md) | En ligne |
| Türkçe | ✅ | [README.tr.md](README.tr.md) | En ligne |
| Deutsch | ✅ | [README.de.md](README.de.md) | En ligne |
| Français | ✅ | ✅ ce document | En ligne |

Envie d'ajouter une nouvelle langue ? Consulte le « guide de traduction » dans [CONTRIBUTING.md](CONTRIBUTING.md) :
il suffit d'ajouter un dictionnaire à l'interface et un fichier README.<code-de-langue>.md à la documentation.

## Licence et conformité

- Ce projet est publié sous **AGPL-3.0** : tu peux librement utiliser, modifier et distribuer ce logiciel,
  mais les versions modifiées (y compris lorsqu'un service est fourni via le réseau) doivent être publiées en open source sous la même licence.
  Alléger ton propre jeu n'est soumis à aucune restriction ; l'obligation d'open source ne se déclenche que lors de la distribution d'une version modifiée.
- Mentions complètes des dépendances tierces et des implémentations de référence des formats :
  [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)
  (y compris les notes de conformité LGPL de pystray, les remerciements pour le format Ren'Py et les limites des programmes externes)
- Pour contribuer, commence par lire [CONTRIBUTING.md](CONTRIBUTING.md) ;
  les vulnérabilités passent par le canal de signalement privé décrit dans [SECURITY.md](SECURITY.md).
- Ren'Py est une marque déposée / un projet de Tom Rothamel et d'autres ; ce projet n'a aucun lien d'affiliation avec lui :
  c'est un outil tiers indépendant mis à disposition de la communauté Ren'Py.
