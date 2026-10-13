// Local retained smoke only. Run with: docker exec -i -w /var/lib/ghost/current
// newsroom-smoke-ghost-1 node < tests/newsletter/ghost_owner_fixture.cjs
// Disposable known fixture login: owner@example.test / GhostSmoke-LocalOnly-20261012!
const assert = require('node:assert/strict');

(async () => {
    assert.equal(process.env.url, 'http://localhost:19080');
    assert.equal(process.env.database__connection__host, 'ghost-db');
    assert.equal(process.env.database__connection__password, 'smoke-mysql');
    const db = await require('mysql2/promise').createConnection({
        host: process.env.database__connection__host,
        user: process.env.database__connection__user,
        password: process.env.database__connection__password,
        database: process.env.database__connection__database
    });
    try {
        const [owners] = await db.execute("SELECT id FROM users WHERE email=? AND name=?", ['owner@example.test', 'Smoke owner']);
        assert.equal(owners.length, 1, 'Expected existing isolated smoke owner');
        const hash = await require('@tryghost/security').password.hash('GhostSmoke-LocalOnly-20261012!');
        const [result] = await db.execute("UPDATE users SET password=?,status='active' WHERE id=?", [hash, owners[0].id]);
        assert.equal(result.affectedRows, 1);
        console.log('PASS: known local smoke-owner login prepared; no credentials printed');
    } finally {
        await db.end();
    }
})().catch(() => {
    console.error('Isolated smoke-owner preparation failed');
    process.exitCode = 1;
});
