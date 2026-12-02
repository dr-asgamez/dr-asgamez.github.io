# Installation : 3 actions, environ 10 minutes

Un seul compte est nécessaire : **GitHub** (gratuit). Il héberge le site et lance la mise à jour chaque mercredi à 6h30.
Le site sera accessible à l'adresse `https://VOTRE-PSEUDO.github.io`, non référencé par les moteurs de recherche.

## 1. Créer le compte GitHub (5 min)

https://github.com/signup : adresse email, mot de passe et **pseudo** (court, sans espace, par exemple `asgamez`).
Ce pseudo formera l'adresse du site.

## 2. Créer le dépôt vide (2 min)

1. En haut à droite : **+** → **New repository**.
2. *Repository name* : exactement `VOTRE-PSEUDO.github.io` (par exemple `asgamez.github.io`).
3. Cocher **Public**. Ne rien ajouter d'autre (pas de README). Cliquer **Create repository**.
4. Dans ce dépôt : **Settings → Pages**. Sous *Build and deployment → Source*, choisir **GitHub Actions**.

## 3. Autoriser Claude à déposer le code (2 min)

Sur claude.ai : **Paramètres → Connecteurs → GitHub → Connecter**. Lors de l'installation de l'application GitHub de Claude,
choisir **Only select repositories** → le dépôt `VOTRE-PSEUDO.github.io`.

Puis écrire « c'est fait » dans la conversation. Claude dépose le code ; la première mise à jour démarre seule
(10 à 30 minutes), puis le site est en ligne.

---

### Facultatif, plus tard

- **Clé API NCBI** (accès PubMed plus rapide) : compte sur ncbi.nlm.nih.gov → *Account settings* → *API Key Management* → *Create*,
  puis sur GitHub : dépôt → **Settings → Secrets and variables → Actions → New repository secret**, nom `NCBI_API_KEY`.
  Le secret `NCBI_EMAIL` (votre adresse) peut être ajouté de la même façon.
- **Résumés rédigés par IA** : secret `ANTHROPIC_API_KEY` (clé créée sur console.anthropic.com, crédits prépayés).
- **Notification en cas d'échec** : GitHub envoie un email au propriétaire du dépôt quand la mise à jour échoue.
  Réglage : https://github.com/settings/notifications → section *Actions*.

### À savoir

Le dépôt est public : le code, la configuration et les données (références publiées) sont visibles par qui connaît l'adresse.
Aucune clé ni donnée personnelle n'y figure, car les clés sont stockées dans les secrets GitHub, qui ne sont jamais publics.
