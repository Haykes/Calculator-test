# Une calculatrice à trois niveaux de test

Cet exercice suit le même calcul depuis un service PHP jusqu’à l’interface web, en passant par un contrôleur Symfony.

## Ce que j’ai appris

J’ai appris à choisir ce que chaque test doit vérifier. Pour une division par zéro, PHPUnit contrôle l’exception puis la réponse HTTP 400, et Playwright vérifie le message affiché.

## Suivre le même cas de test

| Niveau | Vérification |
| --- | --- |
| [Service PHP](tests/Service/CalculatorServiceTest.php) | La division par zéro déclenche une exception. |
| [Contrôleur Symfony](tests/Controller/CalculatorControllerTest.php) | La requête invalide reçoit une réponse HTTP 400. |
| [Navigateur](tests/e2e/calculator.spec.js) | L’interface affiche `Division by zero`. |

## Lancer les tests

Avec Docker Compose, Make et Node.js, copier `.env.example` dans `.env`. Renseigner `APP_SECRET` et `POSTGRES_PASSWORD` avec deux valeurs hexadécimales aléatoires distinctes.

```sh
make install
make phpunit
npm install
npx playwright install
npx playwright test
```

Les tests navigateur utilisent [localhost:8075](http://localhost:8075). `make coverage` produit le rapport PHPUnit dans `build/coverage/index.html`.

Tous droits réservés.
