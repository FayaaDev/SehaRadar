// Synthetic staff only, guarded against normal Ghost data. Native login is tested separately.
const assert = require('node:assert/strict');
(async () => {
    assert.equal(process.env.url, 'http://localhost:19080');
    assert.equal(process.env.database__connection__password, 'smoke-mysql');
    const db = await require('mysql2/promise').createConnection({host: 'ghost-db', user: 'ghost', password: 'smoke-mysql', database: 'ghost'});
    try {
        const password = await require('@tryghost/security').password.hash('GhostFeedback-SmokeOnly-20261015!');
        for (const role of ['Administrator', 'Editor', 'Author', 'Contributor']) {
            const email = `feedback-${role.toLowerCase()}@example.test`;
            let [users] = await db.execute('SELECT id FROM users WHERE email=?', [email]);
            const id = users[0]?.id || require('node:crypto').randomBytes(12).toString('hex');
            if (!users.length) {
                await db.execute('INSERT INTO users(id,name,slug,email,password,status,created_at,updated_at) VALUES (?,?,?,?,?,\'active\',NOW(),NOW())',
                    [id, `Feedback smoke ${role}`, `feedback-smoke-${role.toLowerCase()}`, email, password]);
                const [roles] = await db.execute('SELECT id FROM roles WHERE name=?', [role]);
                assert.equal(roles.length, 1);
                await db.execute('INSERT INTO roles_users(id,role_id,user_id) VALUES (?,?,?)', [require('node:crypto').randomBytes(12).toString('hex'), roles[0].id, id]);
            }
        }
        console.log('PASS: isolated synthetic staff fixture prepared');
    } finally {await db.end();}
})().catch(err => {console.error(err.message); process.exitCode = 1;});
