// Move the existing Ghost-owned node; never copy or reconstruct editorial HTML.
for (const article of document.querySelectorAll('body.post-template:not(.tag-weekly-newsletter) article.single')) {
    if (article.querySelector('.single-header > aside.epinews-expert-statement')) continue;
    const content = article.querySelector('.single-content');
    const title = article.querySelector('.single-header > .single-title');
    const first = content && Array.from(content.childNodes).find(node =>
        node.nodeType !== 8 && !(node.nodeType === 3 && !node.textContent.trim()));
    if (title && first?.nodeType === 1 && first.matches('aside.epinews-expert-statement')) {
        title.after(first);
    }
}
