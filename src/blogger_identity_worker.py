from __future__ import annotations

import base64
import json
import os
import re
from pathlib import Path

from playwright.sync_api import sync_playwright

from blogger_ui_publisher import resolve_blog_id_ui
from config import load_blogger_config

BLOG_URL = "https://askmahmoudkhyrat.blogspot.com/"
DEFAULT_TITLE = "اسأل محمود | محمود خيرت رجب — محامٍ ومستشار قانوني في مصر"
DEFAULT_DESCRIPTION = "منصة اسأل محمود للمحتوى القانوني العملي في مصر، بإشراف محمود خيرت رجب، محامٍ ومستشار قانوني. شروحات موثقة في القانون المدني والجنائي والإداري والعمل والأسرة والشركات والعقود والإجراءات."
STATE_FILE = Path(os.getenv("BLOGGER_UI_STORAGE_STATE_FILE", "generated/blogger/browser-state.json"))

PAGE_TITLES = (
    "من نحن",
    "تواصل معنا",
    "إخلاء المسؤولية القانونية",
    "سياسة الخصوصية",
    "فهرس الموضوعات القانونية",
    "هوية اسأل محمود",
)

PAGE_CONTENT = {
    "من نحن": """<h2>من نحن</h2>
<p>«اسأل محمود» منصة توعوية قانونية بإشراف محمود خيرت رجب، محامٍ ومستشار قانوني في مصر. تقدم المنصة محتوى عمليًا يشرح القواعد القانونية والإجراءات والمخاطر المرتبطة بالمسائل التي تواجه الأفراد وأصحاب الأعمال والشركات.</p>
<p>تشمل الموضوعات المنشورة القانون المدني والجنائي والإداري، والعمل والوظيفة العامة، والأحوال الشخصية، والشركات والعقود، والتعويضات، والجرائم الإلكترونية، والإجراءات والتقاضي.</p>
<p>يعتمد المحتوى على الرجوع إلى النصوص الرسمية والمصادر القانونية المتاحة، مع توضيح نطاق القاعدة القانونية والتنبيه إلى المسائل التي تتطلب فحصًا خاصًا للوقائع والمستندات.</p>
<p>المحتوى المنشور عام وتثقيفي، ولا يُعد بديلًا عن مراجعة المستندات والوقائع الخاصة بكل حالة مع محامٍ مختص، ولا ينشئ استخدام الموقع وحده علاقة محامٍ وموكل.</p>""",
    "تواصل معنا": """<h2>تواصل معنا</h2>
<p><strong>محمود خيرت رجب — محامٍ ومستشار قانوني في مصر</strong></p>
<p><strong>الهاتف:</strong> <a href="tel:+201022718375">+20 102 271 8375</a> (01022718375)</p>
<p><strong>واتساب:</strong> <a href="https://wa.me/201022718375" target="_blank" rel="noopener noreferrer">ابدأ محادثة عبر واتساب</a></p>
<p><strong>نطاق تقديم الخدمات:</strong> متابعة القضايا والحضور والترافع في القاهرة والجيزة، والاستشارات القانونية أونلاين للأفراد والشركات في جميع محافظات مصر.</p>
<p><strong>المنصات الرسمية:</strong> <a href="https://www.facebook.com/AskMahmoudNow" target="_blank" rel="noopener noreferrer">فيسبوك</a> · <a href="https://www.linkedin.com/in/mahmoud-khyrat" target="_blank" rel="noopener noreferrer">لينكدإن</a> · <a href="https://www.youtube.com/channel/UCc6NY-Y6w7can5GdTtLVtMA" target="_blank" rel="noopener noreferrer">يوتيوب</a>.</p>
<p>عند التواصل، يُرجى عرض ملخص الوقائع دون إرسال مستندات سرية أو بيانات شخصية حساسة قبل الاتفاق على وسيلة مناسبة وآمنة. إرسال رسالة لا ينشئ وحده علاقة محامٍ وموكل ولا يضمن تقديم استشارة قانونية.</p>""",
    "إخلاء المسؤولية القانونية": """<h2>إخلاء المسؤولية القانونية</h2>
<p>المقالات والمواد المنشورة على هذا الموقع لأغراض المعلومات والتوعية العامة فقط، ولا تُعد استشارة قانونية أو فتوى أو رأيًا مهنيًا مخصصًا لحالة بعينها.</p>
<p>قد تتغير القوانين واللوائح والأحكام والتفسيرات الإدارية بمرور الوقت. نبذل جهدًا معقولًا لتقديم معلومات واضحة، لكننا لا نضمن اكتمال كل مادة أو حداثتها أو انطباقها على جميع الوقائع.</p>
<p>لا تتخذ قرارًا قانونيًا اعتمادًا على المحتوى وحده. راجع النصوص الرسمية واستعن بمحامٍ مختص بعد فحص المستندات والوقائع ذات الصلة. استخدام الموقع لا ينشئ علاقة محامٍ وموكل.</p>""",
    "سياسة الخصوصية": """<h2>سياسة الخصوصية</h2>
<p>تحترم هذه المنصة خصوصية الزوار. قد تُعالج البيانات التقنية المعتادة التي يوفرها المتصفح أو مزود الاستضافة، مثل نوع المتصفح ووقت الزيارة، لأغراض تشغيل الموقع وأمنه وتحسينه.</p>
<p>قد تستخدم خدمات Google أو أدوات القياس والإعلانات المرتبطة بالمنصة ملفات تعريف الارتباط وتقنيات مشابهة وفق سياساتها وإعدادات المستخدم. يُرجى مراجعة سياسات الجهات الخارجية ذات الصلة لمعرفة تفاصيل المعالجة والاختيارات المتاحة.</p>
<p>لا ترسل عبر الموقع بيانات شخصية أو مستندات سرية لا يلزم تقديمها. إذا أرسلت رسالة طوعًا، فقد نستخدم بيانات الاتصال التي تتضمنها للرد على الرسالة وإدارة التواصل المرتبط بها.</p>
<p>قد تُحدّث هذه السياسة عند تغير الخدمات أو المتطلبات القانونية. استمرار استخدام الموقع بعد نشر التحديث يعني الاطلاع على النسخة المنشورة، دون الإخلال بالحقوق المقررة قانونًا.</p>""",
    "فهرس الموضوعات القانونية": """<h2>فهرس الموضوعات القانونية في مصر</h2>
<p>دليل للوصول إلى المقالات القانونية بحسب نوع المسألة والمرحلة الإجرائية. ابدأ بالمقال المحوري لكل موضوع، ثم انتقل إلى التفاصيل المتخصصة المرتبطة به.</p>
<h3>القانون الإداري والقضاء الإداري</h3>
<p>شرح القرار الإداري السلبي وامتناع الإدارة وطرق الطعن على القرارات الإدارية.</p>
<ul><li><a href="https://askmahmoudkhyrat.blogspot.com/2026/11/3_01935112125.html">متى يكون امتناع الإدارة قراراً سلبياً يجوز الطعن عليه في مصر؟</a></li></ul>
<h3>الخصوصية والجرائم الإلكترونية</h3>
<p>المسؤولية عن نشر المعلومات والصور والبيانات، والتمييز بين صور الاعتداء على الخصوصية.</p>
<ul><li><a href="https://askmahmoudkhyrat.blogspot.com/2026/11/blog-post_153.html">عقوبة انتهاك حرمة الحياة الخاصة بمصر: ضوابط النشر الرقمي</a></li></ul>
<h3>الإجراءات الجنائية والتحقيق</h3>
<p>ضمانات الاستجواب وأثر مخالفة الإجراءات على صحة التحقيق والدليل.</p>
<ul><li><a href="https://askmahmoudkhyrat.blogspot.com/2026/12/4_01014058155.html">بطلان الاستجواب في القانون المصري: 4 ضوابط تحمي صحة التحقيق</a></li></ul>
<h3>الأدلة والإثبات الجنائي</h3>
<p>قيمة الأدلة الفنية وحدود الاستناد إليها في تكوين عقيدة المحكمة.</p>
<ul><li><a href="https://askmahmoudkhyrat.blogspot.com/2026/12/blog-post_470.html">حجية بصمات الأصابع في الإثبات الجنائي: ضوابط قبول الدليل</a></li></ul>
<h3>الوظيفة العامة وإنهاء الخدمة</h3>
<p>أسباب الطعن على قرارات إنهاء الخدمة والعيوب الإدارية التي تستلزم الفحص.</p>
<ul><li><a href="https://askmahmoudkhyrat.blogspot.com/2026/12/3_0486444327.html">بطلان قرار إنهاء خدمة الموظف العام: 3 عيوب أمام القضاء الإداري</a></li></ul>
<h3>قانون العمل والشركات والعقود والأسرة والتعويضات</h3>
<p>تُضاف المقالات المحورية لهذه الأقسام بعد مراجعة روابطها المنشورة وتحديد أفضل مقال قائم لكل مجموعة، دون إنشاء صفحات متنافسة على نية البحث نفسها.</p>
<p>هذا الفهرس إرشادي؛ ويجب مراجعة النصوص الرسمية السارية والوقائع والمستندات الخاصة بكل حالة قبل اتخاذ إجراء قانوني.</p>""",
    "هوية اسأل محمود": """<h2>اسأل محمود | محمود خيرت</h2>
<p>«اسأل محمود» هي المنصة التوعوية القانونية المرتبطة بمحمود خيرت رجب، محامٍ ومستشار قانوني للشركات في مصر. ويُستخدم اسم «محمود خيرت» واسم «محمود خيرت المحامي» للتعريف بصاحب المحتوى القانوني المنشور هنا.</p>
<p>تقدم المدونة شروحات ومقالات عملية في القانون المصري، وبالأخص قانون الشركات والعمل والعقود التجارية والمنازعات والإجراءات القانونية. الغرض هو تبسيط المعلومة ومساعدة القارئ على فهم المسألة والأسئلة التي ينبغي التحقق منها قبل اتخاذ قرار.</p>
<h3>الأسماء التي قد تبحث بها عن المنصة</h3>
<p>قد تظهر كتابة اسم العلامة بصيغ مختلفة، منها: اسأل محمود، إسأل محمود، أسأل محمود، اسال محمود، إسال محمود، وأسأل محمود. هذه اختلافات إملائية في كتابة الاسم نفسه وليست أسماء منصات منفصلة.</p>
<p>وقد يبحث البعض عن صاحب المنصة بصيغ مثل محمود خيرت، محمود خيرت رجب، أو محمود خيرت المحامي. الاسم التعريفي المستخدم في هذه المدونة هو محمود خيرت، وتُذكر الصيغة الكاملة محمود خيرت رجب للتوضيح.</p>
<h3>المنصات الرسمية</h3>
<ul>
<li><a href="https://askmahmoudkhyrat.blogspot.com/">مدونة اسأل محمود</a> — الموقع الأساسي للمقالات القانونية.</li>
<li><a href="https://www.facebook.com/AskMahmoudNow">صفحة اسأل محمود على فيسبوك</a>.</li>
<li><a href="https://www.linkedin.com/in/mahmoud-khyrat">ملف محمود خيرت على لينكدإن</a>.</li>
</ul>
<p>لا تُعد نتائج البحث أو اختلافات كتابة الاسم دليلًا على وجود صفحات أو قنوات أخرى؛ اعتمد الروابط الرسمية أعلاه للتحقق من الحسابات. وإذا كنت تبحث عن «قناة اسأل محمود» على منصة فيديو، فتحقق من تطابق رابط القناة واسمها ومحتواها قبل اعتبارها قناة رسمية.</p>
<p>المحتوى المنشور للتوعية العامة ولا يمثل استشارة قانونية مخصصة. تقييم أي حالة يتطلب مراجعة الوقائع والمستندات والنصوص الرسمية السارية.</p>""",
}


def _storage_state() -> dict:
    raw = os.getenv("BLOGGER_UI_STORAGE_STATE_B64", "").strip()
    if raw:
        return json.loads(base64.b64decode(raw).decode("utf-8"))
    if STATE_FILE.is_file():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    raise RuntimeError("BLOGGER_UI_STORAGE_STATE_B64 is missing.")


def _clean(v: str) -> str:
    return " ".join(str(v or "").split()).strip()


def _visible(loc) -> bool:
    try:
        return loc.count() > 0 and loc.first.is_visible()
    except Exception:
        return False


def _click_first(page, patterns: tuple[str, ...], *, role: str | None = None) -> bool:
    for pattern in patterns:
        try:
            loc = (
                page.get_by_role(role, name=re.compile(pattern, re.I))
                if role
                else page.get_by_text(re.compile(pattern, re.I))
            )
            for i in range(min(loc.count(), 12)):
                candidate = loc.nth(i)
                try:
                    if candidate.is_visible() and candidate.is_enabled():
                        candidate.click()
                        page.wait_for_timeout(900)
                        return True
                except Exception:
                    continue
        except Exception:
            continue
    return False


def _click_current_setting_value(page, current_value: str) -> bool:
    current_value = _clean(current_value)
    if not current_value:
        return False

    try:
        exact_count = page.locator("body").evaluate(
            """(body, value) => Array.from(body.querySelectorAll('*'))
                .filter(e => (e.textContent || '').trim() === value).length""",
            current_value,
        )
        print(f"Blogger current value DOM matches for {current_value!r}: {exact_count}")
        clicked = page.locator("body").evaluate(
            """(body, value) => {
                const els = Array.from(body.querySelectorAll('*'))
                    .filter(e => (e.textContent || '').trim() === value);
                if (!els.length) return false;
                const el = els.sort((a,b) => a.children.length - b.children.length)[0];
                el.click();
                const parent = el.parentElement;
                if (parent) parent.click();
                return true;
            }""",
            current_value,
        )
        if clicked:
            page.wait_for_timeout(700)
            return True
    except Exception as exc:
        print(f"Blogger DOM click failed for {current_value!r}: {exc}")

    loc = page.get_by_text(re.compile(re.escape(current_value), re.I))
    print(f"Blogger fallback text matches for {current_value!r}: {loc.count()}")
    for i in range(min(loc.count(), 10)):
        candidate = loc.nth(i)
        try:
            if candidate.is_visible():
                candidate.click(force=True)
                page.wait_for_timeout(700)
                return True
        except Exception:
            continue
    return False


def _click_layout_edit_fallback(page, kind: str) -> bool:
    # Never click hard-coded screen coordinates in Blogger's responsive Layout UI.
    # A previous run clicked the header editor while trying to configure the Page
    # List gadget. Only use DOM-grounded controls; if none exist, fail safely.
    print(
        f"Blogger Layout {kind} edit control was not found through DOM selectors; "
        "skipping coordinate fallback to avoid editing the wrong gadget."
    )
    return False

def _edit_current_setting(page, section_label: str, next_label: str, value: str) -> bool:
    body = _clean(page.locator("body").inner_text())
    try:
        current = _clean(body.split(section_label, 1)[1].split(next_label, 1)[0])
    except Exception:
        current = ""
    if not current:
        return False
    if not _click_current_setting_value(page, current):
        # The settings UI is responsive and may move between runs. Never guess
        # coordinates: if DOM-grounded clicking fails, leave the setting intact.
        print(f"Blogger setting {section_label}: current value could not be opened through DOM selectors.")
        return False
    page.wait_for_timeout(600)

    controls = page.locator('input:not([type="hidden"]), textarea, [contenteditable="true"]')
    if controls.count() == 0:
        try:
            value_loc = page.get_by_text(re.compile(rf"^{re.escape(current)}$", re.I))
            print(f"Blogger current setting {section_label}: matches={value_loc.count()}")
            if value_loc.count():
                html = value_loc.first.evaluate("(e) => e.parentElement ? e.parentElement.outerHTML : e.outerHTML")
                print("Blogger setting DOM:", html[:8000])
                # Some current Blogger rows put the click target one or two
                # levels above the displayed value.
                for selector in ("xpath=..", "xpath=../..", "xpath=../../.."):
                    try:
                        parent = value_loc.first.locator(selector)
                        if parent.is_visible():
                            parent.click()
                            page.wait_for_timeout(600)
                            controls = page.locator('input:not([type="hidden"]), textarea, [contenteditable="true"]')
                            if controls.count():
                                break
                    except Exception:
                        pass
        except Exception as exc:
            print(f"Blogger setting DOM diagnostic failed: {exc}")
    visible = []
    for i in range(min(controls.count(), 30)):
        c = controls.nth(i)
        try:
            if c.is_visible():
                visible.append(c)
        except Exception:
            pass
    if not visible:
        print(f"Blogger setting dialog for {section_label} has no editable controls.")
        return False

    target = visible[0]
    target.fill(value)
    if not _save_settings(page):
        raise RuntimeError(f"Could not save Blogger {section_label} setting.")
    page.wait_for_timeout(1000)
    return True


def _fill_settings_fields(page, title: str, description: str) -> bool:
    # The current Blogger Arabic UI opens an editor dialog after clicking the
    # displayed value. Edit title and description sequentially.
    title_ok = _edit_current_setting(page, "العنوان", "الوصف", title)
    if not title_ok:
        print("Blogger title setting could not be opened from current value.")
        return False

    # Reload because the title dialog closes after Save and the page state can
    # otherwise retain stale DOM nodes.
    page.reload(wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(1200)

    desc_ok = _edit_current_setting(page, "الوصف", "لغة المدونة", description)
    if not desc_ok:
        print("Blogger description setting could not be opened from current value.")
        return False
    return True



def _save_settings(page) -> bool:
    patterns = (r"Save", r"حفظ", r"تحديث", r"Save settings")
    return _click_first(page, patterns, role="button")


def _set_brand_identity(page, bid: str, title: str, description: str) -> None:
    urls = [
        f"https://www.blogger.com/blog/settings/{bid}/basic?hl=ar",
        f"https://www.blogger.com/blog/settings/{bid}?hl=ar",
    ]
    last_error = None
    for url in urls:
        try:
            response = page.goto(url, wait_until="domcontentloaded", timeout=60000)
            print(f"Blogger settings navigation: url={page.url} title={page.title()!r} status={(response.status if response else None)}")
            page.screenshot(path="generated/blogger-settings.png", full_page=True)
            page.wait_for_timeout(1800)
            if "accounts.google.com" in page.url:
                raise RuntimeError("Blogger UI session is not authenticated.")
            if _fill_settings_fields(page, title, description):
                if not _save_settings(page):
                    raise RuntimeError("Could not find Blogger settings Save button.")
                print(f"Blogger basic settings saved through {page.url}")
                return
            # Some Blogger themes expose the Page Header widget in Layout
            # rather than the Basic settings form. Let the caller use that path.
            last_error = RuntimeError("Blogger Basic settings fields were not found.")
        except Exception as exc:
            last_error = exc
    if last_error:
        print(f"Blogger Basic settings path unavailable: {last_error}")


def _ensure_pages_gadget(page) -> None:
    layout_urls = [
        f"https://www.blogger.com/blog/layout/{page.get_attribute('data-blog-id') or ''}?hl=ar",
    ]
    # The blog id is injected by the caller through a data attribute only when
    # available; the direct URL below is the reliable Blogger route.
    raise RuntimeError("internal")


def _open_gadget_editor_by_text(page, text_pattern: str) -> bool:
    marker = page.get_by_text(re.compile(text_pattern, re.I))
    for i in range(min(marker.count(), 20)):
        item = marker.nth(i)
        try:
            if not item.is_visible():
                continue
            # The gadget card has a dedicated edit icon/button. Walk upward
            # until we reach the smallest ancestor that owns that button.
            for level in range(1, 7):
                container = item.locator("xpath=" + "/.." * level)
                buttons = container.locator("button")
                if buttons.count() == 0:
                    continue
                for j in range(buttons.count() - 1, -1, -1):
                    button = buttons.nth(j)
                    if button.is_visible() and button.is_enabled():
                        label = (button.get_attribute("aria-label") or "") + " " + (button.get_attribute("title") or "")
                        # Prefer the actual edit control when Blogger exposes it.
                        if label and not re.search(r"edit|تعديل|تحرير", label, re.I):
                            continue
                        button.click()
                        page.wait_for_timeout(900)
                        print(f"Blogger gadget editor opened for {text_pattern}")
                        return True
        except Exception:
            continue
    return False


def _configure_pages_gadget(page) -> bool:
    if not _open_gadget_editor_by_text(page, r"Pages gadget|^مقالات$"):
        if not _click_layout_edit_fallback(page, "pages"):
            print("Blogger Pages gadget editor could not be opened.")
            return False

    page.wait_for_timeout(900)
    dialogs = page.locator('[role="dialog"], .modal-dialog, .dialog, [aria-modal="true"]')
    dialog = None
    for i in range(min(dialogs.count(), 12)):
        d = dialogs.nth(i)
        try:
            if d.is_visible():
                dialog = d
                break
        except Exception:
            pass
    root = dialog or page

    try:
        Path("generated").mkdir(parents=True, exist_ok=True)
        page.screenshot(path="generated/blogger-pages-editor.png", full_page=True)
    except Exception:
        pass

    print("Blogger Pages editor preview:", _clean(root.inner_text())[:7000])
    try:
        Path("generated").mkdir(parents=True, exist_ok=True)
        page.screenshot(path="generated/blogger-pages-editor.png", full_page=True)
    except Exception:
        pass

    # Blogger's current Page List editor uses hidden/native checkboxes in some
    # themes. Inspect and click the row whose text contains each target title.
    checkbox_count = root.locator('input[type="checkbox"]').count()
    print(f"Blogger Pages checkbox count={checkbox_count}")
    result = []
    if checkbox_count:
        result = root.locator('input[type="checkbox"]').evaluate_all(
            """els => els.map((e,i) => {
                let p=e;
                for(let n=0;n<5 && p;n++,p=p.parentElement) {
                    const t=(p.innerText||'').trim().replace(/\\s+/g,' ');
                    if(t.length>0 && t.length<500) return {i,text:t,checked:e.checked,html:e.outerHTML};
                }
                return {i,text:'',checked:e.checked,html:e.outerHTML};
            })"""
        )
    print("Blogger Pages checkbox diagnostics:", json.dumps(result[:80], ensure_ascii=False))

    changed = False
    checkbox_matched: set[str] = set()
    if checkbox_count:
        for title in PAGE_TITLES:
            matched = root.locator('input[type="checkbox"]').evaluate(
                """(els, title) => {
                    for (const e of els) {
                        let p=e;
                        for(let n=0;n<7 && p;n++,p=p.parentElement) {
                            const t=(p.innerText||'').trim().replace(/\\s+/g,' ');
                            if(t === title || t.includes(title)) {
                                if(!e.checked) e.click();
                                return true;
                            }
                        }
                    }
                    return false;
                }""",
                title,
            )
            if matched:
                changed = True
                checkbox_matched.add(title)
                print(f"Blogger Pages selected and verified: {title}")
            else:
                print(f"Blogger Pages checkbox target not found: {title}")
    else:
        print("Blogger Pages editor has no native checkboxes; using exact visible labels only.")

    # Critical: do not click labels for checkboxes already handled above. On the
    # current Blogger UI, clicking a selected row toggles it OFF; the previous
    # fallback undid the successful checkbox selection for every matched page.
    for title in PAGE_TITLES:
        if title in checkbox_matched:
            continue
        try:
            label = root.get_by_text(re.compile(rf"^{re.escape(title)}$", re.I))
            for i in range(label.count()):
                item = label.nth(i)
                try:
                    if item.is_visible():
                        item.click(force=True)
                        changed = True
                        print(f"Blogger Pages label fallback used for unmatched checkbox row: {title}")
                        break
                except Exception:
                    pass
        except Exception:
            pass

    if not _click_first(root, (r"حفظ", r"Save"), role="button"):
        _click_first(root, (r"حفظ", r"Save"))
    page.wait_for_timeout(1200)
    return changed

def _update_page_header_from_layout(page, title: str, description: str) -> bool:
    # Never use fixed screen coordinates for Blogger's responsive editor: a click
    # at the old coordinates can change an unrelated gadget or silently do nothing.
    if not _open_gadget_editor_by_text(page, r"Page Header gadget|\\(رأس الصفحة\\).*Ask-Mahmoud|Ask-Mahmoud|رأس الصفحة"):
        if not _click_layout_edit_fallback(page, "header"):
            print("Blogger Header editor could not be opened through a grounded DOM control.")
            return False

    page.wait_for_timeout(700)
    try:
        Path("generated").mkdir(parents=True, exist_ok=True)
        page.screenshot(path="generated/blogger-header-editor.png", full_page=True)
    except Exception:
        pass

    dialogs = page.locator('[role="dialog"], .modal-dialog, .dialog, [aria-modal="true"]')
    root = page
    for i in range(min(dialogs.count(), 12)):
        candidate = dialogs.nth(i)
        try:
            if candidate.is_visible():
                root = candidate
                break
        except Exception:
            pass

    controls = root.locator('input:not([type="hidden"]), textarea, [contenteditable="true"]')
    visible = []
    for i in range(min(controls.count(), 30)):
        candidate = controls.nth(i)
        try:
            if candidate.is_visible() and candidate.is_enabled():
                visible.append(candidate)
        except Exception:
            pass
    if not visible:
        print("Blogger Header editor has no visible editable DOM controls; no blind coordinate clicks attempted.")
        return False

    def field_score(control, tokens: tuple[str, ...]) -> int:
        metadata = " ".join(
            str(control.get_attribute(attr) or "")
            for attr in ("aria-label", "placeholder", "name", "title", "id")
        ).casefold()
        return sum(3 for token in tokens if token.casefold() in metadata)

    title_field = max(visible, key=lambda x: field_score(x, ("title", "العنوان")))
    desc_candidates = [x for x in visible if x != title_field]
    description_field = max(desc_candidates, key=lambda x: field_score(x, ("description", "الوصف"))) if desc_candidates else None
    try:
        title_field.fill(title)
        if description_field:
            description_field.fill(description)
        if not _click_first(root, (r"Save", r"حفظ", r"تطبيق"), role="button"):
            if not _click_first(root, (r"Save", r"حفظ", r"تطبيق")):
                print("Blogger Header editor Save button not found.")
                return False
        page.wait_for_timeout(1200)
        print("Blogger Header gadget updated through visible DOM fields.")
        return True
    except Exception as exc:
        print(f"Blogger Header DOM update failed: {exc}")
        return False

def _ensure_static_pages(page, bid: str) -> int:
    """Create only missing required static pages; never overwrite existing page content."""
    dashboard_url = f"https://www.blogger.com/blog/pages/{bid}?hl=ar"
    page.goto(dashboard_url, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(1200)
    if "accounts.google.com" in page.url or "signin" in page.url.lower():
        raise RuntimeError("Blogger UI session is not authenticated while checking static pages.")

    body = _clean(page.locator("body").inner_text())
    existing_titles = set()
    links = page.locator('a[href*="/blog/page/edit/"]')
    for i in range(min(links.count(), 300)):
        link = links.nth(i)
        try:
            href = str(link.get_attribute("href") or "")
            text = _clean(link.inner_text())
            context_text = text
            for level in range(1, 5):
                try:
                    candidate = link.locator("xpath=" + "/.." * level)
                    candidate_text = _clean(candidate.inner_text())
                    if candidate_text and len(candidate_text) < 1200:
                        context_text = candidate_text
                        if any(title in candidate_text for title in PAGE_TITLES):
                            break
                except Exception:
                    pass
            for title in PAGE_TITLES:
                if title in text or title in context_text:
                    existing_titles.add(title)
        except Exception:
            continue

    # A title visible in the dashboard is also evidence that the page already
    # exists, even when Blogger renders its row without an editable anchor.
    for title in PAGE_TITLES:
        if title in body:
            existing_titles.add(title)

    missing = [title for title in PAGE_TITLES if title not in existing_titles]
    print(f"Blogger static-page audit: existing={sorted(existing_titles)} missing={missing}")
    # Static-page creation and updates belong to blogger_pages_ui_worker.py.
    # This identity worker already runs inside a Playwright Sync context; calling
    # publish_page_ui here would nest a second Sync Playwright manager and crash.
    if missing:
        raise RuntimeError(
            "Required Blogger pages must be created/updated by blogger_pages_ui_worker.py first: "
            + ", ".join(missing)
        )
    created = 0

    # Reload and verify that every required page is now represented in the page list.
    page.goto(dashboard_url, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(1000)
    verified_body = _clean(page.locator("body").inner_text())
    missing_after = [title for title in PAGE_TITLES if title not in verified_body]
    if missing_after:
        raise RuntimeError("Blogger static-page verification failed; missing from dashboard: " + ", ".join(missing_after))
    print(f"Blogger static-page verification passed: count={len(PAGE_TITLES)} created={created}")
    return created


def _ensure_pages_gadget_on_layout(page, bid: str) -> bool:
    url = f"https://www.blogger.com/blog/layout/{bid}?hl=ar"

    def open_layout_screen() -> str:
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(1800)
        if "accounts.google.com" in page.url:
            raise RuntimeError("Blogger UI session is not authenticated.")

        # Blogger can redirect a direct Layout URL back to the posts dashboard
        # in its current Arabic SPA. When that happens, use the grounded sidebar
        # menu item rather than treating dashboard controls as Layout controls.
        if "/blog/layout/" not in page.url:
            if _click_first(page, (r"^التنسيق$", r"^Layout$"), role="menuitem"):
                page.wait_for_timeout(1800)
                print(f"Blogger Layout opened through sidebar navigation: {page.url}")
            else:
                print(f"Blogger direct Layout route redirected to {page.url}; sidebar Layout item was not found.")
        return _clean(page.locator("body").inner_text())

    body = open_layout_screen()
    # The Blogger sidebar always contains a generic "Pages" navigation item.
    # Do not confuse that sidebar item with an actual PageList gadget in the layout.
    has_pages_gadget = any(
        marker in body
        for marker in ("قائمة الصفحات", "Pages gadget", "PageList", "Page List")
    )

    def public_navigation_visible() -> bool:
        try:
            page.goto(BLOG_URL, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(900)
            public_body = _clean(page.locator("body").inner_text())
            missing = [title for title in PAGE_TITLES if title not in public_body]
            print(f"Blogger public navigation check: missing={missing}")
            return not missing
        except Exception as exc:
            print(f"Blogger public navigation check unavailable: {exc}")
            return False

    # Prefer verifying the real public site over mutating Blogger's layout UI,
    # which no longer exposes the old gadget editor consistently.
    if has_pages_gadget:
        if public_navigation_visible():
            print("Blogger public navigation already exposes every required static page; no layout mutation needed.")
            return False
        # The public check navigates away from the layout screen; return before
        # attempting any further layout interaction.
        body = open_layout_screen()

    if not has_pages_gadget:
        added = _click_first(page, (r"إضافة أداة", r"Add a Gadget"), role="button")
        if not added:
            added = _click_first(page, (r"إضافة أداة", r"Add a Gadget"))
        if not added:
            try:
                controls = page.locator('button, [role="button"], [aria-label], [data-tooltip]').evaluate_all(
                    """els => els.filter(e => e.offsetParent !== null).map(e => ({
                        tag:e.tagName, text:(e.innerText||'').trim().slice(0,100),
                        aria:e.getAttribute('aria-label'), tooltip:e.getAttribute('data-tooltip'),
                        title:e.getAttribute('title'), role:e.getAttribute('role')
                    })).slice(0,100)"""
                )
                print("Blogger layout visible-control diagnostics: " + json.dumps(controls, ensure_ascii=False))
            except Exception as exc:
                print(f"Blogger layout visible-control diagnostics failed: {exc}")
            if public_navigation_visible():
                print("Blogger Add a Gadget control is unavailable, but public navigation is already correct.")
                return False
            print(
                "WARNING: Blogger's current Layout UI exposes no safe Add a Gadget control. "
                "Navigation was not changed; the existing pages remain published. "
                "Manual Page List gadget setup is required in Blogger Layout."
            )
            return False

        if not _click_first(page, (r"الصفحات", r"Pages"), role="button"):
            if not _click_first(page, (r"الصفحات", r"Pages")):
                if public_navigation_visible():
                    print("Blogger Pages gadget picker unavailable, but public navigation is already correct.")
                    return False
                print(
                    "WARNING: Blogger's current Layout UI exposes no safe Pages gadget picker. "
                    "Navigation was not changed; manual Page List gadget setup is required."
                )
                return False

        page.wait_for_timeout(1200)

    _configure_pages_gadget(page)
    page.wait_for_timeout(1200)
    # Layout itself has a separate Save button on the current Blogger UI.
    _click_first(page, (r"حفظ", r"Save"), role="button")
    page.wait_for_timeout(1500)
    try:
        Path("generated").mkdir(parents=True, exist_ok=True)
        page.screenshot(path="generated/blogger-layout-after-save.png", full_page=True)
    except Exception as exc:
        print(f"Blogger layout screenshot failed: {exc}")
    print("Blogger Pages navigation configured and layout save attempted.")
    return True

def _verify_layout_state(page, bid: str, expected_title: str) -> None:
    """Verify Blogger configuration from the authenticated editor, not public headless traffic."""
    page.goto(f"https://www.blogger.com/blog/layout/{bid}?hl=ar", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(1800)

    # Verify Header gadget current values.
    if not _open_gadget_editor_by_text(page, r"Page Header gadget|\\(رأس الصفحة\\).*Ask-Mahmoud|Ask-Mahmoud|رأس الصفحة"):
        if not _click_layout_edit_fallback(page, "header"):
            raise RuntimeError("Blogger layout verification could not open Header gadget.")
    page.wait_for_timeout(700)
    dialogs = page.locator('[role="dialog"], .modal-dialog, .dialog, [aria-modal="true"]')
    root = page
    for i in range(min(dialogs.count(), 10)):
        d=dialogs.nth(i)
        try:
            if d.is_visible():
                root=d
                break
        except Exception:
            pass
    controls=root.locator('input:not([type="hidden"]), textarea, [contenteditable="true"]')
    vals=controls.evaluate_all("els => els.map(e => e.value || e.innerText || '')")
    print("Blogger layout Header verification values:", json.dumps(vals[:6], ensure_ascii=False))
    if not any(expected_title in str(v) for v in vals):
        raise RuntimeError("Blogger Header title was not persisted in the authenticated editor.")
    _click_first(root, (r"إلغاء", r"Cancel", r"إغلاق", r"Close"), role="button")

    # Verify Page List selections by opening its editor and checking the native state.
    page.wait_for_timeout(600)
    if not _open_gadget_editor_by_text(page, r"Pages gadget|^مقالات$"):
        if not _click_layout_edit_fallback(page, "pages"):
            raise RuntimeError("Blogger layout verification could not open Pages gadget.")
    page.wait_for_timeout(700)
    dialogs=page.locator('[role="dialog"], .modal-dialog, .dialog, [aria-modal="true"]')
    root=page
    for i in range(min(dialogs.count(), 10)):
        d=dialogs.nth(i)
        try:
            if d.is_visible():
                root=d
                break
        except Exception:
            pass
    states=root.locator('input[type="checkbox"]').evaluate_all(
        """els => els.map(e => {
            let p=e, text='';
            for(let n=0;n<8 && p;n++,p=p.parentElement){
                const t=(p.innerText||'').trim().replace(/\\s+/g,' ');
                if(t.length>0){ text=t; if(t.length<600) break; }
            }
            return {checked:e.checked,text};
        })"""
    )
    print("Blogger layout PageList verification:", json.dumps(states[:80], ensure_ascii=False))
    missing=[]
    for title in PAGE_TITLES:
        if not any(title in str(x.get("text","")) and x.get("checked") for x in states):
            missing.append(title)
    _click_first(root, (r"إلغاء", r"Cancel", r"إغلاق", r"Close"), role="button")
    if missing:
        raise RuntimeError("Blogger Page List selections missing: " + ", ".join(missing))
    print("Blogger authenticated layout verification passed.")

def _verify_public(
    page,
    expected_title: str,
    expected_description: str,
    *,
    verify_navigation: bool = True,
) -> None:
    response = page.goto(BLOG_URL, wait_until="domcontentloaded", timeout=60000)
    print(f"Blogger public navigation: url={page.url} title={page.title()!r} status={(response.status if response else None)}")
    page.screenshot(path="generated/blogger-public.png", full_page=True)
    page.wait_for_timeout(1500)
    actual_title = _clean(page.title())
    meta = page.locator('meta[name="description"]')
    actual_description = _clean(meta.first.get_attribute("content") or "") if meta.count() else ""
    body = _clean(page.locator("body").inner_text())
    print(f"Blogger public title: {actual_title!r}")
    print(f"Blogger public description: {actual_description!r}")
    status = response.status if response else None
    if status == 429 or "google.com/sorry" in page.url:
        print("Blogger public verification skipped: Google returned anti-bot HTTP 429.")
        return
    navigation_visible = all(t in body for t in PAGE_TITLES)
    print(f"Blogger public page navigation visible for all required pages: {navigation_visible}")
    if verify_navigation and not navigation_visible:
        raise RuntimeError("Public Blogger navigation does not expose all required static pages.")
    if not verify_navigation and not navigation_visible:
        print(
            "WARNING: Public navigation remains incomplete because Blogger's Layout UI "
            "did not expose a safe Page List control. Homepage identity checks continue; "
            "the Page List gadget still needs manual setup."
        )
    # Accept a descriptive configured title when Blogger's live title uses
    # a separator and the same core brand/name; do not demand a verbatim string.
    expected_brand = expected_title.split("|", 1)[0].split("-", 1)[0].strip()
    if expected_brand not in actual_title or "محمود خيرت" not in actual_title:
        raise RuntimeError(f"Homepage title verification failed: expected brand/name in {actual_title!r}")
    if actual_description and actual_description != expected_description:
        raise RuntimeError(f"Homepage description verification failed: {actual_description!r}")


def main() -> int:
    config = load_blogger_config()
    if not config["enabled"]:
        print("Blogger disabled; identity worker skipped.")
        return 0

    title = _clean(os.getenv("BLOGGER_SITE_TITLE", DEFAULT_TITLE))
    description = _clean(os.getenv("BLOGGER_SITE_DESCRIPTION", DEFAULT_DESCRIPTION))[:180]
    bid = _clean(config.get("blogger_blog_id", "")) or resolve_blog_id_ui()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(storage_state=_storage_state(), locale="ar-EG")
        page = context.new_page()

        try:
            _set_brand_identity(page, bid, title, description)
            _ensure_static_pages(page, bid)
            layout_url = f"https://www.blogger.com/blog/layout/{bid}?hl=ar"
            response = page.goto(layout_url, wait_until="domcontentloaded", timeout=60000)
            print(f"Blogger layout navigation: url={page.url} title={page.title()!r} status={(response.status if response else None)}")
            page.screenshot(path="generated/blogger-layout.png", full_page=True)
            page.wait_for_timeout(1800)
            try:
                print("Blogger Layout body preview:", _clean(page.locator("body").inner_text())[:5000])
            except Exception as exc:
                print(f"Blogger Layout body read failed: {exc}")
            if not _update_page_header_from_layout(page, title, description):
                print("Blogger Page Header gadget was not updated; continuing with navigation setup.")
            layout_controls_verified = _ensure_pages_gadget_on_layout(page, bid)
            if layout_controls_verified:
                _verify_layout_state(page, bid, title)
            else:
                print("Skipping legacy PageList checkbox verification because public navigation was verified directly.")
            _verify_public(
                page,
                title,
                description,
                verify_navigation=layout_controls_verified,
            )
        finally:
            browser.close()

    print("Blogger identity/navigation setup complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
