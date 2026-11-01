(() => {
    for (const container of document.querySelectorAll('[data-weekly-print-id]')) {
        const id = container.getAttribute('data-weekly-print-id');
        if (!/^[a-f0-9]{24}$/.test(id || '')) continue;
        const path = `/api/public/weekly/${id}/print`;
        fetch(path, {cache: 'no-store', credentials: 'omit', redirect: 'error', headers: {Accept: 'application/json'}, signal: AbortSignal.timeout(3000)})
            .then(response => response.ok && /^application\/json(?:\s*;|$)/i.test(response.headers.get('content-type') || '') ? response.json() : null)
            .then(data => {
                if (!data || data.available !== true || data.download_url !== `${path}.pdf`) return;
                const link = container.querySelector('a');
                if (!link) return;
                link.setAttribute('href', data.download_url);
                const main = container.closest('main');
                const numbering = main && Array.from(main.querySelectorAll('.gh-content p')).find(paragraph =>
                    /الأسبوع الوبائي/.test(paragraph.textContent) && /ترقيم\s+MMWR\b/i.test(paragraph.textContent)
                );
                if (numbering) numbering.after(container);
                container.hidden = false;
            })
            .catch(() => {});
    }
})();
