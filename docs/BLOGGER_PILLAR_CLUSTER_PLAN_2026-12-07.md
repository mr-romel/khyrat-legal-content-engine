# Blogger SEO / GEO / AEO execution plan — 2026-12-07

## Scope and evidence

Source: successful public technical audit run `47880511353`, generated 2026-12-07 19:41 Cairo time.
- 150 posts in the public feed; 363 sitemap URLs.
- 104 article pages inspected.
- 104/104 inspected pages share the same generic meta description.
- 137 internal links between known posts; 29 feed posts had no detected internal link.
- Canonical URLs present and noindex absent on all inspected pages.
- Existing pages already expose BlogPosting structured data; 0 invalid JSON-LD blocks in the inspected sample.
- Audit checks are public HTTP/HTML checks only. They do not establish Google indexing, rankings, clicks, or AI citations.
- 434 proposed internal-link pairs are review-only. Title overlap is not proof of contextual/legal relevance.

## Priority content clusters and proposed pillar destinations

Counts below are title matches in the 150-post feed, not unique search-demand estimates. Do not create a second near-duplicate pillar if an existing page can be strengthened.

| Priority | Cluster | Feed title matches | Candidate existing pillar |
|---|---|---:|---|
| P0 | الامتناع الإداري والقرار السلبي والطعن أمام مجلس الدولة | 37 | [متى يكون امتناع الإدارة قراراً سلبياً يجوز الطعن عليه في مصر؟](https://askmahmoudkhyrat.blogspot.com/2026/11/3_01935112125.html) |
| P0 | انتهاك حرمة الحياة الخاصة والخصوصية الرقمية والنشر | 35 | [عقوبة انتهاك حرمة الحياة الخاصة بمصر: ضوابط النشر الرقمي](https://askmahmoudkhyrat.blogspot.com/2026/11/blog-post_153.html) |
| P0 | بطلان الاستجواب وضمانات التحقيق الجنائي | 21 | [بطلان الاستجواب في القانون المصري: 4 ضوابط تحمي صحة التحقيق](https://askmahmoudkhyrat.blogspot.com/2026/12/4_01014058155.html) |
| P1 | حجية بصمات الأصابع في الإثبات الجنائي | 17 | [حجية بصمات الأصابع في الإثبات الجنائي: ضوابط قبول الدليل](https://askmahmoudkhyrat.blogspot.com/2026/12/blog-post_470.html) |
| P1 | إنهاء خدمة الموظف العام والطعن على القرار | 11 | [بطلان قرار إنهاء خدمة الموظف العام: 3 عيوب أمام القضاء الإداري](https://askmahmoudkhyrat.blogspot.com/2026/12/3_0486444327.html) |
| P1 | جريمة التحرش: الأركان والإثبات وتشديد العقوبة | 10 | [جريمة التحرش في القانون المصري: أركانها وحالات تشديد العقوبة](https://askmahmoudkhyrat.blogspot.com/2026/12/blog-post_218.html) |
| P2 | المسؤولية القانونية عن نشر المحتوى والصور والبيانات | Cross-cluster | Build as a sub-hub under privacy only after deduplicating the 33-post privacy cluster |
| P2 | جرائم بطاقات الدفع الإلكتروني | 1 | Strengthen the existing article; no evidence for a separate cluster page yet |
| P2 | قرارات الإسكان والتراث والمشروعات العمرانية | 1 | Keep as a timely standalone explainer; verify the underlying official decisions |
| P2 | ضوابط امتحانات الثانوية العامة وآثارها القانونية | 1 | Keep as a timely standalone explainer; verify the relevant Ministry/official circular |

## Required work on each P0/P1 cluster

1. Select one canonical pillar URL from the candidate above after a legal/editorial review.
2. Give it a complete answer-first opening: direct answer, jurisdiction (Egypt), date/current-law note, and a short scope statement.
3. Add a table of contents and practical subheadings covering elements, legal basis, procedure, evidence, deadlines only when verified, common mistakes, and FAQs.
4. Link each genuinely relevant supporting article to the pillar and back from the pillar. Do not link merely because titles overlap.
5. Rework supporting articles so each answers a distinct search intent. Where two pages substantially duplicate one another, compare content and Search Console data before merging, redirecting, or changing canonical.
6. Write a unique meta description grounded in each article's actual answer. Preserve the existing title and URL unless a documented reason requires change.
7. Validate Article/BlogPosting and BreadcrumbList output. Do not add FAQPage markup solely to seek a Google FAQ rich result; visible FAQs may remain useful to readers.
8. Add OG description where the theme safely supports it. Do not patch the live Blogger XML theme without a validated backup and rollback plan.

## Cannibalization controls

The largest observed overlaps are:
- 37 titles on administrative inaction / negative administrative decisions.
- 35 titles on privacy / online publication.
- 21 titles on interrogation invalidity.
- 17 titles on fingerprint evidence.

Before publishing more angles in these clusters, the content planner should check the canonical cluster and existing URLs. A new angle is justified only when it addresses a materially different question, audience, procedural stage, or evidence issue.

## Automation and safety gates

- Blogger trend discovery remains Blogger-only.
- Facebook and LinkedIn content remains sourced only from the designated Google Sheets editorial queue.
- Never auto-delete or redirect legal articles based only on title similarity.
- All Egyptian legal citations, statutory amendments, deadlines, and case-law propositions require source verification before publication.
- Keep live theme changes separate from content/API changes; retain a restorable backup.
- Report results with changed URL counts, before/after meta values, HTTP verification, and Search Console measurements where available.


## Exact-title duplicate check

A normalized exact-title comparison across all 150 public-feed posts found **0 exact duplicate titles** in the feed snapshot. This does not rule out near-duplicate intent, duplicate content under different titles, repeated imagery, or duplicates among older archive URLs outside the feed sample. Therefore no live post should be deleted solely because its title resembles another title.

## Updated title-match counts

A stricter phrase-based scan of the same 150-post feed returned:
- Administrative inaction / negative decisions: 37.
- Privacy / private-life violations: 35.
- Interrogation: 21.
- Fingerprint evidence: 17.
- Public employee termination: 11.
- Harassment: 10.

These are overlapping title matches, not a mutually exclusive partition of posts or a measure of search demand.


## Search Console baseline (last 30 days, connector snapshot 2026-12-07)

- The connected Search Console property returned one Search Analytics row in the last-30-day request: query `أسباب حفظ المحضر الإداري`, one impression, zero clicks, average position 75, country Egypt, desktop, date 2026-11-07.
- The same date-range request returned the submitted sitemap `/sitemap.xml` with 317 submitted URLs, zero errors, zero warnings, last downloaded 2026-12-05.
- The connector plan limits accessible history to the last 30 days. A 90-day request was rejected by that plan limit; no older data is inferred here.
- This is a sparse connector response, not proof that the site had exactly one impression across every possible Search Console report or search surface. Recheck after the next 28-day window and compare like-for-like.


## Mandatory legal-review flag — privacy pillar candidate

Candidate page: [عقوبة انتهاك الخصوصية الإلكترونية في القانون المصري: الدليل العملي قبل النشر](https://askmahmoudkhyrat.blogspot.com/2026/12/blog-post_821.html)

The current opening overstates the statutory test by describing publication of any personal photo/news/data online without explicit consent as automatically constituting a completed crime. Article 25 of Law 175/2018 specifically addresses, among other listed acts, publication of information/news/photos that **violate a person's privacy without consent**; the privacy-violation element must not be omitted. Article 26 is a separate, narrower offence requiring deliberate use of an information program/technology to process another person's personal data for linking it to content contrary to public morals or displaying it in a way that may affect reputation or honour. Do not collapse Article 25 and Article 26 into a general rule about any non-consensual publication.

Before this page is promoted to the pillar:
1. Rewrite the answer-first opening to state the elements and distinguish Articles 25 and 26.
2. Check the exact penalty ranges against the Official Gazette text and identify which statutory paragraph applies to each factual pattern.
3. Avoid claiming that consent alone resolves every privacy question; evaluate the nature of the information, the privacy interest, publication context, and any other applicable law.
4. Cite the Official Gazette PDF and verify whether later amendments or related statutes affect the specific claim.

Primary text: https://escc.gov.eg/assets/docs/law-175-2018.pdf
Official law index: https://www.escc.gov.eg/laws.html


### Proposed safer answer-first wording for lawyer approval

> قد يشكل نشر معلومات أو أخبار أو صور عن شخص عبر الإنترنت جريمة وفق المادة 25 من قانون مكافحة جرائم تقنية المعلومات رقم 175 لسنة 2018 متى كان النشر ينتهك خصوصيته وتم دون رضاه؛ لذلك لا يصح اعتبار كل نشر لصورة أو معلومة دون موافقة جريمة تلقائيًا من غير فحص طبيعة المحتوى ومدى مساسه بالخصوصية وسياق نشره. وتختلف المادة 26 عن ذلك، إذ تتطلب تعمد استخدام برنامج أو تقنية معلوماتية لمعالجة معطيات شخصية للغير وربطها بمحتوى منافٍ للآداب العامة أو إظهارها بطريقة من شأنها المساس باعتباره أو شرفه.

This is a proposed editorial correction, not a live Blogger edit. Verify the complete article, applicable paragraphs, penalties, and any related legislation before publishing the revised wording.
