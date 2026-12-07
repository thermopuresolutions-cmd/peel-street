# Peel Street — Shorts de fruits automatiques

Chaque nuit, ce dépôt écrit un épisode (Claude), crée les images (Gemini), anime les scènes avec les voix des personnages (Veo 3.1 Lite), monte le Short avec sous-titres (ffmpeg) et le programme sur ta chaîne YouTube pour 17 h. Les histoires sont en arcs « Part 1 / Part 2 / Part 3 ». Budget plafonné à 50 $ US par mois dans `config.yaml`.

## Ce que tu fais une seule fois (environ 45 minutes)

### 1. La chaîne YouTube (5 min)
1. Va sur youtube.com, connecté avec ton compte Google.
2. Photo de profil > **Paramètres** > **Ajouter ou gérer vos chaînes** > **Créer une chaîne**.
3. Nom : **Peel Street** (ou ce que tu veux). Valide ton numéro de téléphone si YouTube le demande.

### 2. La clé Claude (5 min)
1. Va sur **platform.claude.com**, crée un compte.
2. **Billing** : ajoute 10 $ de crédit et mets une limite de dépense mensuelle (ex. 5 $).
3. **API Keys** > **Create Key** > copie la clé (commence par `sk-ant-`).

### 3. La clé Gemini, pour les images et la vidéo (10 min)
1. Va sur **aistudio.google.com** > **Get API key** > **Create API key** (ça crée un projet Google Cloud).
2. Clique sur **Set up billing** à côté de la clé et ajoute ta carte (Veo n'a pas de version gratuite).
3. Copie la clé (commence par `AIza`).
4. Dans **console.cloud.google.com** > **Facturation** > **Budgets et alertes**, crée une alerte à 50 $.

### 4. La permission de publier sur YouTube (15 min)
Dans **console.cloud.google.com**, sur le **même projet** :
1. **API et services** > **Bibliothèque** > cherche **YouTube Data API v3** > **Activer**.
2. **API et services** > **Écran de consentement OAuth** (Google Auth Platform) : type **Externe**, nom « Peel Street », ton courriel. Puis onglet **Audience** > **Publier l'application** (en production). Important : sinon l'autorisation expire au bout de 7 jours.
3. **Identifiants** > **Créer des identifiants** > **ID client OAuth** > type **Application Web**. Dans **URI de redirection autorisés**, ajoute exactement : `https://developers.google.com/oauthplayground`. Crée, puis copie l'**ID client** et le **Code secret du client**.
4. Va sur **developers.google.com/oauthplayground** :
   - Roue dentée en haut à droite > coche **Use your own OAuth credentials** > colle l'ID client et le code secret.
   - À gauche, dans la case « Input your own scopes », colle : `https://www.googleapis.com/auth/youtube.upload` > **Authorize APIs**.
   - Choisis ton compte puis **la chaîne Peel Street**. Google affiche « application non validée » : clique **Paramètres avancés** > **Accéder à Peel Street** > **Continuer**.
   - Clique **Exchange authorization code for tokens** et copie le **Refresh token** (commence par `1//`).

### 5. Les secrets dans GitHub (5 min)
Dans ce dépôt : **Settings** > **Secrets and variables** > **Actions** > **New repository secret**, cinq fois :

| Nom | Valeur |
|---|---|
| `ANTHROPIC_API_KEY` | la clé Claude |
| `GEMINI_API_KEY` | la clé Gemini |
| `YT_CLIENT_ID` | l'ID client OAuth |
| `YT_CLIENT_SECRET` | le code secret du client |
| `YT_REFRESH_TOKEN` | le refresh token |

### 6. Premier test
Onglet **Actions** > **Peel Street - Short du jour** > **Run workflow** > `privacy` = **unlisted** > **Run**. Environ 15 minutes plus tard, un Short non répertorié apparaît sur ta chaîne. S'il est bon, c'est parti : le workflow tourne tout seul chaque nuit et programme le Short pour 17 h.

## Ensuite
Rien à faire. Chaque jour : 1 Short programmé à 17 h, l'historique des arcs est sauvegardé dans `state/`, une copie des vidéos est gardée 7 jours dans l'onglet Actions. GitHub t'envoie un courriel si quelque chose plante.

Réglages possibles dans `config.yaml` : nombre de Shorts par jour, heure de publication, modèle vidéo (Lite ou Fast), plafonds de dépense. Idées d'histoires : ajoute-les dans `bible/series.yaml` sous `ideas_from_tristan`.
