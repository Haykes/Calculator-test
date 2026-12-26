import { test, expect } from '@playwright/test';

test.describe('Calculatrice TDD', () => {
    test.beforeEach(async ({ page }) => {
        await page.goto('http://localhost:8075/');
    });

    test('Titre de la page correct', async ({ page }) => {
        await expect(page.locator('h1')).toHaveText('Calculatrice TDD');
    });

    const operations = [
        { name: 'Addition fonctionne correctement', a: '10', b: '5', button: '#add', expected: '15' },
        { name: 'Soustraction fonctionne correctement', a: '20', b: '5', button: '#subtract', expected: '15' },
        { name: 'Multiplication fonctionne correctement', a: '3', b: '5', button: '#multiply', expected: '15' },
        { name: 'Division fonctionne correctement', a: '30', b: '2', button: '#divide', expected: '15' },
        { name: 'Gestion de la division par zéro', a: '10', b: '0', button: '#divide', expected: 'Division by zero' },
    ];

    for (const { name, a, b, button, expected } of operations) {
        test(name, async ({ page }) => {
            await page.fill('#number1', a);
            await page.fill('#number2', b);
            await page.click(button);

            await expect(page.locator('#result')).toHaveText(expected);
        });
    }

    test('Historique affiche les calculs précédents', async ({ page }) => {
        await page.fill('#number1', '6');
        await page.fill('#number2', '2');
        await page.click('#multiply');

        const historyList = page.locator('#history-list li');

        await expect(historyList.first()).toContainText('6 × 2 = 12');
    });

    test('Effacement de l\'historique fonctionne correctement', async ({ page }) => {
        await page.click('#clear-history');

        const historyList = page.locator('#history-list');
        await expect(historyList).toBeEmpty();
    });
});
