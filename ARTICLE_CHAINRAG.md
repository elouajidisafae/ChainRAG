# ChainRAG — Dossier de référence pour l’article

## 1. Positionnement et question de recherche

ChainRAG est une application de génération augmentée par recherche (RAG) conçue pour soumettre l’usage d’un corpus documentaire à des règles explicites et fournir des preuves consultables après une réponse. La recherche vectorielle sélectionne des passages pertinents. La gouvernance détermine qui peut utiliser le corpus et quelles versions sont admissibles. La vérification cryptographique relie les passages retenus à un manifeste documentaire enregistré. L’audit permet de comparer les traces applicatives à des références inscrites dans un registre partagé.

**Question de recherche.** Comment démontrer, pour une requête donnée, que les passages enregistrés comme transmis au modèle proviennent de versions documentaires approuvées, qu’ils correspondent à leur manifeste d’intégrité et qu’une preuve ultérieure permet d’examiner cette utilisation ?

**Proposition.** Utiliser Hyperledger Fabric comme registre des décisions et des références de preuve, IPFS comme stockage adressé par contenu, Qdrant comme index de recherche, PostgreSQL comme stockage des données applicatives privées, et un vérificateur Ed25519 pour les rapports. La contribution du projet est l’intégration de ces mécanismes de bout en bout, de l’autorisation d’un rôle jusqu’au reçu signé d’un audit.

**Mots-clés.** RAG vérifiable, Hyperledger Fabric, gouvernance documentaire, traçabilité, preuve de Merkle, audit, provenance.

## 2. Pourquoi une blockchain dans ChainRAG

Une décision d’approbation change ce que le modèle a le droit d’utiliser. Dans ChainRAG, cette décision doit pouvoir être relue par plusieurs parties et associée à une transaction. Fabric apporte un canal permissionné, des identités d’organisation, des règles de validation et un historique transactionnel. Les chaincodes définissent quels changements sont recevables et quelles références doivent être conservées. En recette, Org1 et Org2 participent au même canal, et le vérificateur utilise Org2 pour relire le registre documentaire.

| Besoin | Rôle de Fabric | Valeur observable |
| --- | --- | --- |
| Gouverner le corpus | Inscrire le statut, la version, l’auteur, les éléments de décision et la racine Merkle | Relier une approbation, un remplacement ou une révocation à une version identifiable |
| Gouverner les accès | Inscrire la nomination, l’ajout, le changement ou le retrait d’un rôle et les mandats d’audit | Examiner l’acteur applicatif, le motif, la date, le compte concerné et la transaction |
| Partager une référence d’intégrité | Enregistrer les empreintes et références hors chaîne dans une transaction | Détecter une modification ultérieure du journal ou du rapport présenté |
| Auditer le traitement d’un incident | Ancrer les événements du dossier de correction | Vérifier leur ordre, leur empreinte et le lien avec la version corrigée |
| Retrouver un rapport | Enregistrer son CID, son empreinte, son périmètre et la référence de signature | Retrouver l’objet chiffré, puis vérifier le rapport et son reçu |

Une base centralisée avec journal append-only et contrôle indépendant peut répondre à une partie du besoin. Fabric devient pertinent quand plusieurs organisations doivent partager les règles et la référence de preuve. Dans le profil Compose, les deux organisations sont déployées sur la même infrastructure de test. Un article doit distinguer cette séparation logique d’un déploiement où les organisations gèrent leurs identités, leurs pairs et leurs clés séparément. Un identifiant de transaction établit la référence d’une décision enregistrée. La fiabilité des observations hors chaîne dépend aussi du backend, du vérificateur et de la protection de leurs accès.

## 3. Travail réalisé par composant

| Composant | Réalisation | Valeur dans le projet |
| --- | --- | --- |
| Fabric `workspace_governance` | Gestion des workspaces, membres, responsables, mandats globaux et historiques de rôle | Donner un cadre commun aux opérations autorisées et rendre les changements d’accès auditables |
| Fabric `document_registry` | Versions, états, CID, SHA-256, manifeste, auteur et décisions | Faire dépendre l’admissibilité RAG du registre de référence |
| Fabric `audit_registry` | Ancrages d’attestations, de journaux RAG, de corrections et de rapports | Relier des preuves hors chaîne aux transactions et à leur périmètre |
| Passerelle Fabric/IPFS | Appels aux chaincodes et lecture/écriture IPFS derrière une API interne | Donner au backend des opérations explicites pour recouper l’identité, l’état et le contenu |
| Module RAG | Extraction documentaire, découpage, scan, embeddings, récupération, contrôles et génération Ollama | Générer à partir d’un contexte sélectionné et contrôlé, avec citations |
| Backend | Intégration des opérations, authentification, orchestration, journaux et collecte de preuves | Appliquer les règles de périmètre sur les opérations normales de l’application |
| Interface React | Parcours adaptés au rôle, revue de versions, chat et preuves, signalements, audit | Rendre les décisions et les références visibles aux personnes qui en ont l’usage |
| PostgreSQL | Comptes, sessions, métadonnées d’import, historique privé, événements et journaux applicatifs | Conserver les éléments nécessaires à l’application et à l’audit hors du registre partagé |
| IPFS et Qdrant | Stockage d’originaux et de rapports chiffrés, index d’extraits | Séparer la conservation et la recherche du registre des décisions |
| Vérificateur | Relecture depuis Org2, recalcul d’empreintes et signature Ed25519 | Fournir une attestation signée et identifier les observations du backend, notamment sur Qdrant |
| Docker Compose | Réseau et volumes dédiés, amorçage des chaincodes et comptes de recette | Partager un protocole de démarrage et répéter la démonstration sur un corpus vierge |

## 4. Gouvernance des utilisateurs et des décisions

| Fonctionnalité | Mise en œuvre | Valeur et preuve |
| --- | --- | --- |
| Comptes par rôle et affectations | Le System Administrator crée les workspaces et nomme un manager. Un compte manager est préparé séparément de son affectation. Les droits opérationnels sont attribués par workspace. | Distinguer l’existence d’un compte de son autorisation sur un corpus. Pour une démonstration, montrer la nomination et les changements dans Role history. |
| Délégation opérationnelle | Le Workspace Manager gère les rôles Document Manager et End User de son espace. Le Document Manager dépose et corrige. L’End User interroge les sources admissibles. | Montrer qu’un compte peut être autorisé dans un espace et refusé dans un autre, avec séparation entre administration, traitement documentaire et consultation. |
| Séparation auteur–validateur | Un manager habilité valide ou rejette une version déposée par un autre utilisateur. La revue certifiée est une option par workspace, avec liaison entre le certificat Fabric du réviseur et son compte applicatif. | Montrer un refus d’auto-validation, puis une décision autorisée. Quand la politique certifiée est activée, distinguer le signataire individuel du certificat technique de la passerelle. |
| Historique des rôles | La preuve associe l’ancien et le nouveau rôle, le motif, l’acteur, la date, la transaction et l’empreinte du certificat Fabric soumetteur. | Reconstituer qui a pris une décision et à quel moment. La révocation puis la réattribution donnent deux décisions distinctes. |
| Mandat d’audit global | L’administrateur attribue le mandat à un compte dédié. Une fois actif, il couvre les workspaces actifs, y compris ceux créés ensuite. | Démontrer la cohérence d’une délégation globale et vérifier sa révocation dans Fabric. |
| Historique privé et activité | PostgreSQL conserve les conversations par compte et espace. La page d’activité montre les actions du compte et indique une transaction quand elle est disponible. | Autoriser un audit par preuve et un suivi individuel tout en limitant la consultation des conversations à leur propriétaire. |

## 5. De l’original aux extraits admissibles

1. **Dépôt.** L’application contrôle la session, le rôle, le workspace et la taille du fichier. Elle extrait le texte, le normalise et le découpe. Le scan recherche des signaux d’injection dans le contenu, notamment des motifs textuels et des caractères Unicode. Le verdict éclaire la revue humaine. Valeur pour l’article : documenter un contrôle précoce des sources avant leur utilisation par le modèle.
2. **Vérification avant enregistrement.** Le backend calcule le SHA-256 de l’original, l’envoie dans IPFS, le relit via son CID et compare l’empreinte. Fabric reçoit ensuite l’identifiant de version, l’auteur, le statut `PENDING`, le CID et le manifeste Merkle. Valeur : associer l’état de gouvernance à une référence de contenu vérifiée.
3. **Approbation et indexation.** Un responsable habilité relit le fichier soumis, le backend vérifie de nouveau son empreinte et prépare l’index. Le RAG contrôle l’état Fabric avant d’utiliser un extrait. Valeur : l’index apporte la rapidité de recherche et le registre gouverne l’admissibilité.
4. **Rejet, remplacement et révocation.** Une version candidate peut rester `PENDING` ou être rejetée pendant que l’ancienne reste approuvée. Une nouvelle approbation remplace la version courante. La version précédente passe à `SUPERSEDED`. Une révocation écarte une version active de l’usage par le chat. Valeur : reconstruire l’évolution du corpus et démontrer une exclusion même si un ancien extrait est encore indexé.

### Trois références pour trois contrôles

| Référence | Question vérifiée |
| --- | --- |
| CID IPFS | Quel objet doit être relu dans le stockage adressé par contenu ? |
| SHA-256 de l’original | Ses octets correspondent-ils à ceux enregistrés pour cette version ? |
| Racine Merkle et nombre de feuilles | Cet extrait appartient-il au manifeste enregistré pour cette version ? |

Le format `chainrag-chunks-v1` associe chaque feuille au document, à la version, à la position du chunk et à son texte. La construction distingue les empreintes de feuille, de nœud et de racine par des préfixes de domaine. La racine tient compte du nombre de feuilles. Le chemin de preuve et la position permettent de vérifier l’appartenance d’un chunk à un manifeste sans transporter tous les extraits. Dans un manifeste à une seule feuille, le chemin peut être vide et la comparaison reste applicable. Voir [l’implémentation Merkle](rag/src/chainrag_rag/contracts/chunk_merkle.py).

## 6. De la question à la preuve RAG

**Avant la génération**, le backend et le pipeline contrôlent le périmètre. Le RAG cherche des candidats dans Qdrant, consulte les états Fabric et vérifie les preuves Merkle avec les manifestes de référence. Le contexte transmis est construit après ces contrôles. Les passages inéligibles sont écartés et la réponse peut être refusée si les sources disponibles sont insuffisantes.

**Après la génération**, l’interface montre les citations, l’identifiant du document, la version et l’extrait. Le journal d’audit reçoit un **Query ID**, les références des chunks envoyés, celles des chunks cités et les empreintes du contexte et de la réponse. Pour les journaux compatibles, il contient également l’empreinte de feuille de chaque chunk. Le journal réside en base applicative. Le backend met son SHA-256 canonique en file dès l’enregistrement du journal. L’auditeur vérifie ensuite sa concordance avec l’ancre Fabric.

**Pendant l’audit**, ChainRAG compare le journal à l’ancre, vérifie que les citations correspondent à des éléments du contexte enregistré et recompute les chemins de Merkle à partir des empreintes de feuilles et des racines Fabric. Les citations sont un sous-ensemble possible des passages transmis. **Trois chunks transmis et une citation** constituent donc un cas valide.

**Interprétation pour l’article.** Un verdict réussi soutient des affirmations sur le périmètre, la provenance et l’intégrité des preuves enregistrées. L’évaluation de la pertinence et de la fidélité sémantique de la réponse forme un axe distinct. Le journal est une observation applicative du contexte et sa concordance avec l’ancre ne constitue pas une attestation indépendante de l’exécution interne du modèle.

## 7. Du signalement au rapport signé

| Fonctionnalité | Travail réalisé | Valeur et démonstration |
| --- | --- | --- |
| Signalement par Query ID | Le compte peut signaler une réponse éligible. Le backend empêche les doublons. Les cas de récurrence peuvent produire des alertes. | Transformer une objection utilisateur en dossier exploitable, avec une référence précise et un historique privé. |
| Traitement d’un dossier | Le manager prend en charge le dossier, demande une correction et peut rattacher une version corrigée. Les événements de correction possèdent un ordre et des références. | Montrer le lien entre le signalement, la décision, l’action documentaire et la preuve de clôture lorsqu’elles existent. |
| Ancrage des événements | Les événements de correction sont liés à l’empreinte précédente et référencés dans Fabric. | Vérifier l’ordre et la concordance des preuves hors chaîne avec les transactions correspondantes. |
| Audit paramétrable | L’auditeur sélectionne une version, un espace, plusieurs espaces ou tous les espaces accessibles et choisit ses contrôles. | Produire un rapport ciblé ou consolidé, avec une synthèse et le détail par workspace. |
| Preuve indépendante d’intégrité | Le vérificateur relit la version depuis Org2 et recalcule les empreintes sur la source IPFS. L’observation Qdrant est attribuée au backend. | Disposer d’une vérification signée et d’une distinction claire entre les observations de chaque composant. |
| Rapport et reçu | Le signataire produit une signature Ed25519. Le backend chiffre le rapport signé avec AES-256-GCM pour IPFS. Fabric conserve le périmètre, le CID, le SHA-256 du paquet signé et la référence de clé. | Rouvrir le rapport depuis IPFS, le vérifier face au registre et rejeter une copie JSON modifiée. |

Les rapports distinguent cinq familles de contrôles : **Document integrity**, **Document lifecycle**, **Access governance**, **RAG traceability** et **Incident follow-up**. Les résultats **Passed**, **Finding**, **Evidence unavailable** et **Not applicable** rendent explicites les limites de couverture. Un journal antérieur à l’enregistrement des empreintes de feuilles peut avoir une ancre valide et une preuve Merkle non recalculable. Un document révoqué peut réussir l’audit d’intégrité tout en restant exclu du contexte RAG.

## 8. Scénario de démonstration principal

1. Le System Administrator crée un workspace RH et nomme son Workspace Manager. Le manager affecte un Document Manager et un End User. Conserver les références de transaction pour ces décisions.
2. Le Document Manager dépose une politique précisant **25 jours de congés**. Relever le document, sa version, le CID, le SHA-256 et la racine Merkle. Observer `PENDING`, puis faire approuver le fichier avec le compte manager.
3. L’End User pose une question sur les congés. Conserver le Query ID, la version affichée et les références des extraits. Montrer que la citation ouvre l’extrait correspondant.
4. L’auditeur vérifie l’ancre automatique du journal et produit un rapport **RAG traceability**. Vérifier le statut de l’ancre, les preuves des feuilles et la concordance des citations. Relever le CID du rapport, son empreinte et sa transaction.
5. Rouvrir le rapport, le télécharger, puis le soumettre à **Verify report**. Répéter avec une copie modifiée pour montrer le rejet.
6. Déposer une politique corrigée à **30 jours**. Avant approbation, vérifier que la première version reste la source admissible. Après approbation, poser une nouvelle question et vérifier la version utilisée. L’ancienne version reste consultable à des fins d’audit.

### Tests et mesures pour étayer l’article

| Hypothèse | Protocole | Preuve ou mesure |
| --- | --- | --- |
| Une autorisation s’applique par espace | Interroger avec un compte autorisé, puis dans un autre espace sans affectation | Résultat d’accès, décision Fabric, rôle effectif |
| La revue respecte la séparation des rôles | Essayer de valider avec un déposant puis avec un manager distinct | Refus, changement de statut, auteur, validateur et transaction |
| Le registre régit les versions admissibles | Questionner pendant que V2 est en attente, puis après son approbation et après une révocation | Version citée, statut du registre et passage écarté malgré sa présence éventuelle dans Qdrant |
| Une preuve lie un passage à sa version | Vérifier un extrait intact, puis modifier le texte ou la position avec la même preuve | Résultat de vérification et racine de référence |
| Une preuve lie le journal à l’objet ancré | Vérifier un journal ancré, puis tester une copie modifiée avec l’ancre d’origine | Empreintes, verdict de concordance et transaction |
| L’audit est reproductible à partir de ses références | Ouvrir et vérifier un rapport exporté, puis une copie altérée | CID, SHA-256, signature et transaction |
| La gouvernance apporte un coût mesurable | Répéter un corpus et des questions identiques en instrumentant recherche, validation des sources, génération et audit | Latence médiane et p95 par étape, taille des preuves et nombre d’appels Fabric |

Pour une comparaison quantitative, préciser les versions du code, de Fabric et des modèles, le matériel, les paramètres de découpage, le corpus, le nombre de répétitions et le périmètre des mesures. Présenter séparément la **qualité documentaire de la réponse** (justesse, qualité des citations) et la **capacité de contrôle** (refus, intégrité, concordance, couverture des preuves). Les résultats de recette fonctionnelle et les résultats d’un benchmark répondent à des questions différentes.

### Exemples déjà observés dans la recette locale

- Le scénario d’intégration a observé la réponse fondée sur V1 pendant que V2 était en attente, puis sur V2 après approbation. Il a aussi observé l’exclusion d’un chunk altéré et d’une version révoquée.
- Un rapport de traçabilité a affiché **Passed** pour une requête récente portant trois chunks transmis et une citation. Les trois anciens journaux du même rapport apparaissaient **Evidence unavailable**. Ce cas illustre la couverture des preuves, avec **1 réussi, 0 anomalie détectée et 3 preuves incomplètes** pour ce rapport particulier.
- Lors d’une recette conteneurisée, les services de stockage, Fabric et la vérification du reçu ont été exercés avec des embeddings et une réponse de test. Ce résultat documente l’intégration et la persistance après redémarrage. Il ne fournit pas de mesure du comportement du modèle réel.

## 9. Limites et perspectives

- **Confiance dans les acteurs et les entrées.** Fabric documente les faits soumis et validés selon les règles du canal. La qualité des déclarations hors chaîne et la manière dont les identités sont provisionnées restent déterminantes. Le certificat de la passerelle identifie un soumetteur technique lorsqu’une identité individuelle n’est pas utilisée.
- **Qualité des documents et de la génération.** Un fichier peut être intègre et contenir une affirmation erronée. Une réponse peut citer un passage valide et mal l’interpréter. Le scanner détecte certains signaux, et une évaluation dédiée reste nécessaire pour la qualité et la résistance aux injections.
- **Disponibilité et confidentialité.** La consultation des originaux et des rapports dépend des services hors chaîne et de leurs données. Les rapports chiffrés nécessitent la clé correspondante pour leur lecture. Un export déchiffré contient des preuves d’audit et relève des règles de traitement de l’organisation.
- **Couverture historique.** Un rapport agrège les éléments accessibles au moment de sa production. Les preuves manquantes, les périodes, les limites de volume et les délais peuvent réduire la couverture. Les résultats signés d’un rapport antérieur reflètent son instant de création.
- **Déploiement.** La topologie de recette facilite les tests. Une validation interorganisationnelle réelle demande des pairs et identités gérés séparément, une politique de gestion des clés et une supervision des services.

## 10. Structure suggérée pour l’article

1. **Introduction** — limites du RAG classique en gouvernance documentaire et formulation de la question de recherche.
2. **Architecture** — position de Fabric, des stockages hors chaîne et de l’index vectoriel.
3. **Méthode** — cycle documentaire, preuve Merkle, sélection du contexte, journal et ancrage.
4. **Gouvernance et audit** — rôles, séparation des responsabilités, incidents, attestation et rapport signé.
5. **Évaluation** — scénarios de refus, transitions de version, intégrité, journal, reçu et mesures de performance si elles ont été recueillies.
6. **Discussion** — niveau de preuve obtenu, mesure de la qualité des réponses et conditions d’un déploiement interorganisationnel.

### Sources techniques du projet

[Architecture de l’application](ARCHITECTURE.md) · [Démarrage de recette](README.md) · [Chaincodes](blockchain/chaincodes) · [Backend](backend/app.py) · [Workflow RAG](rag/src/chainrag_rag/graph/workflow.py) · [Contrôles d’audit](backend/audit_report_checks.py) · [Génération des rapports](backend/audit_reports.py) · [Vérificateur Ed25519](audit/verifier_service.py)
