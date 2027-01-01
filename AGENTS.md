# AGENTS.md

## 0) Repository and workflow invariants (highest priority)

- The only writable repository for this product is exactly `ArianGhsm/Dentistry1402TUMS`. Verify `origin` before every write; similarly named repositories are read-only evidence.
- Canonical code is an exact GitHub commit. Production `storage/` is canonical data; verified ignored laptop/server-only snapshots are recovery copies.
- `bot_runtime/` is the canonical source for Telegram/Bale runtime. Live state, credentials, logs and service releases remain outside Git.
- `main` is integration/release only. Feature branches start at an immutable declared SHA and do not rebase/pull mid-task; a feature branch itself never deploys.
- **Owner rule (2026-10-26): the laptop is removed from the work path.** Development and release both happen through GitHub and on the Iran VPS itself. An agent may merge its own PR to `main` once CI is green, then releases that exact `origin/main` SHA from a clean release worktree on the VPS with `pwsh -File scripts/run_release_gate.ps1 -ReleaseSha <sha> -ServerConfig local -Deploy` (dry-run first with `-DryRun`). `-ServerConfig local` runs the same gate steps locally with sudo instead of SSH; the SSH server-config form remains only as a fallback.
- Feature-branch completion and integrated-release completion are distinct. Only an integrated release requires backup, exact-SHA canonical deploy and live verification. A docs/tests/workflow-only change with no production code change does not trigger an empty production deploy.
- The canonical release command requires `-ReleaseSha <exact-origin-main-sha>`. Deploy never creates or pushes a Git commit and never rewrites source files.
- The canonical website production release path is `scripts/run_release_gate.ps1` -> `scripts/deploy_site_vps.ps1`; `scripts/complete_task.ps1` is only an alias into that same gate. The retired cPanel/FTP deployer files have been removed from the working tree; Git history is evidence only and no operational workflow may invoke or recreate them.
- Shared contracts and high-risk hotspots are defined in `docs/SHARED_CONTRACTS.md` and `docs/DEVELOPMENT_WORKFLOW.md`. `AGENTS.md`, `DEPLOY.md` and `docs/DEVELOPMENT_WORKFLOW.md` must remain semantically aligned; contradictory release instructions are a failing contract.
- No agent lock-in is allowed. Any capable agent, including Codex, must be able to continue from the exact SHA plus repository docs/contracts/tests.

اصل اساسی: اگر بعد تغییر فایل های md و اینستراکشن ها نیاز به تغغیر داشتند(حذف کردن یا اضافه کردن موارد) حتما چک کن و انجام بده. مثلا یک قابلیتی حذف، اصول سایت تغییر یا چیزهایی به سایت اضافه شود(و یا موارد دیگر)

دستورالعمل اجرایی اصلی برای کل پروژه Dentistry1402TUMS.

## 1) مرز محصول (کل سایت)
- این پروژه یک سایت آموزشی چندبخشی است، نه یک پیام‌رسان مستقل.
- مسیرهای اصلی سایت باید کاربرد آموزشی/عملیاتی خود را حفظ کنند: `/app/`, `/grades/`, `/exams/`, `/notes/`, `/resources/`, `/account/`, `/forms/`, `/buy/`, `/admin/`.
- صدور جزوه‌های محافظت‌شده فقط در ربات تلگرام انجام می‌شود. سایت هیچ viewer، پنل مدیریت جزوه خصوصی، API تحویل PDF یا state دستگاه مطالعه ندارد؛ `/account/devices/` فقط نشست‌های واقعی ورود به حساب سایت را نمایش و لغو می‌کند. سایت فقط هویت canonical شامل نام کامل، کد ملی و موبایل تأییدشده را پس از احراز کامل اتصال ربات و درخواست HMAC-signed سرویس ارائه می‌کند.
- UX تلگرام‌مانند فقط برای `/chat/` و بخش‌های تنظیمات/پروفایل مرتبط با چت مجاز است.
- هیچ بخش غیرچتی نباید به الگوی پیام‌رسان تبدیل شود.
- ورودی پروتز ۱۴۰۲ باید از همان مسیرهای shared سایت (`/chat/`, `/forms/`, `/grades/`, `/notes/`, `/exams/`) با cohort/query یا config مناسب استفاده کند؛ state چت و نمرات آن جدا می‌ماند اما shell و فایل‌بندی UI نباید برایش fork جداگانه داشته باشد. مالک سایت در همه بخش‌های پروتز دسترسی دارد.

## 2) معماری کلان (کل پروژه)
- Frontend: چندصفحه‌ای (MPA) با HTML/CSS/JS در `public_html/`.
- Backend: APIهای PHP در `public_html/api/` و `public_html/chat/` و `public_html/grades/`.
- صفحه خانه shared سایت در `public_html/app/` باید کارت‌ها و entryهای cohort-driven خود را از config مشترک cohort در auth store بگیرد (service flags + route map) و نباید برای هر ورودی جدید با HTML hardcode جداگانه branch شود.
- فرم‌ها/نظرسنجی‌های جدید از ماژول یکپارچه `public_html/forms/` و `public_html/api/forms_api.php` استفاده می‌کنند.
- خرید گروهی و ثبت‌نام سایت از `public_html/buy/` و `public_html/api/payments_api.php` استفاده می‌کند و نباید به انتقال وجه مبهم تبدیل شود. محصولات مستقل ربات می‌توانند deep-link opaque و قابل لغو داشته باشند، اما تعریف و مخاطب آن‌ها در storage مشترک تلگرام/بله می‌ماند و فقط سفارش، callback، verify، تراکنش و reconciliation از backend پرداخت فعلی سایت استفاده می‌کند؛ این قابلیت نباید کاتالوگ `/buy/` را mirror یا خراب کند.
- «فروش فایل» محصول مستقل ربات است و source of truth مالی/مخاطب آن همان `payment_offers` و backend پرداخت موجود می‌ماند؛ فایل منبع فقط در تلگرام خصوصی مالک دریافت و به‌صورت metadata امن Telegram ثبت می‌شود و بایت منبع نباید به storage دائمی VPS کپی شود. خرید و تحویل این نوع محصول فقط در Telegram مجاز است؛ واترمارک، fingerprint و شخصی‌سازی PDF به تصمیم مالک کامل از ربات حذف شده است و نباید برگردد. جزوات هوش مصنوعی و دنت‌نوتی که هویت فایل/پیام مبدأ آن با ثبت فعال کانال خصوصی دقیقاً تطبیق دارد و پرداختش دوباره بررسی می‌شود، به شکل PDF اصلی بدون قفل فوروارد تحویل می‌شوند. سایر فایل/رسانه‌های فروشی همان فایل اصلی با `protect_content` هستند. Bale نباید برای این محصول سفارش بسازد یا لینک Telegram را با username بله حدس بزند.
- مرکز آپلود شخصی مالک از `public_html/files/` و `public_html/api/content_tools_api.php` استفاده می‌کند؛ ساخت/مدیریت فقط مالک است اما لینک‌های عمومی فایل از `/files/f/` و دانلود از API بدون login برای دارنده لینک قابل دسترسی‌اند.
- Pastebin شخصی مالک از `public_html/paste/` و `public_html/api/content_tools_api.php` استفاده می‌کند؛ ساخت/مدیریت فقط مالک است اما لینک‌های عمومی paste از `/paste/p/` و raw view از API بدون login برای دارنده لینک قابل دسترسی‌اند.
- آپلودر HTML موقت از `public_html/html-uploader/` و `public_html/api/html_uploader_api.php` استفاده می‌کند؛ هر دارنده‌ی لینک uploader می‌تواند فایل HTML تک‌فایلی آپلود کند و خروجی عمومی آن از `/html/p/` فقط با لینک مستقیم باز می‌شود. صفحه‌های HTML آپلودشده باید با sandbox/CSP ایزوله سرو شوند و نباید به session یا origin اصلی سایت دسترسی هم‌ارز بگیرند.
- **بازنشستگی (تصمیم مالک ۲۰۲۶-۱۱-۱۲، سایت ربات‌محور):** صفحه‌های `/notes/` (همهٔ زیرمسیرها)، `/resources/` و `/dis-request/` (و `/dis-request/manage/`) به یک صفحهٔ اعلان «این بخش به ربات منتقل شد» با لینک آزمون‌ها و خانه تبدیل شدند؛ جزوه‌ها، منابع و درخواست‌ها از ربات‌های تلگرام و بله ارائه می‌شوند. APIها و داده‌های پشت آن‌ها (`notes_api.php` و storage) دست نخورده باقی می‌مانند و نباید حذف شوند؛ بازگرداندن UI این بخش‌ها فقط با درخواست صریح مالک.
- آرشیو منابع/جزواتی که از داخل سایت قابل افزودن، ویرایش یا حذف است از `public_html/notes/`، `public_html/notes/files/` و `public_html/api/notes_api.php` استفاده می‌کند؛ HTML صفحات فقط shell نمایشی است و کارت‌های منابع نباید به‌عنوان state قابل مدیریت داخل HTML ثابت نگه‌داری شوند. آپلود مستقیم فایل منبع و فایل‌منیجر فولدری هاست دانلود هم باید از همین ماژول و API مشترک استفاده کنند، نه از مسیر موازی.
- بررسی روزانه تکلیف‌های نوید از snapshot و login موجود `navid_service.php`
  استفاده می‌کند. کپچا فقط از action امضاشده owner-only برای Telegram صادر
  می‌شود و پاسخ فقط برای challenge همان روز پذیرفته می‌شود. snapshot موفق اول
  baseline خاموش است و نباید همه تکلیف‌های تاریخی را اعلان کند؛ فقط assignment
  key جدید بعدی از `notifications_enqueue_navid_assignment` وارد اعلان canonical
  سایت می‌شود. ربات‌ها feed یا read-state موازی نمی‌سازند. قرارداد کامل در
  `bot_runtime/docs/NAVID_DAILY_AUTOMATION.md` است.
- همیاد فقط از حساب تأییدشدهٔ مالک با APIهای `hamiad_*` خوانده می‌شود. پس از همگام‌سازی کامل و معتبر، snapshot خصوصی `hamiad/assignments-snapshot.json` در `DENT_STORAGE_ROOT` ذخیره می‌شود و با deploy جایگزین نمی‌گردد؛ فهرست خالی یا پاسخ نامعتبر/قطع ارتباط نباید آخرین snapshot را پاک کند. وضعیت `CLOSED` به‌تنهایی نه ارسال تکلیف است و نه پایان مهلت. تاریخ شروع، تاریخ تحویل، آخرین مهلت و وضعیت پذیرش مستقل هستند و فقط تاریخ دقیق معتبر مبنای یادآوری deadline قرار می‌گیرد. هنگام نمایش snapshot قدیمی برچسب واضح لازم است و هیچ یادآوری جدیدی نباید از داده stale صادر شود. قرارداد جزئی در `docs/HAMIAD_ASSIGNMENTS.md` است.
- همهٔ برنامه‌های رسمی امتحانات حضوری ترم جاری (میان‌ترم و پایان‌ترم، مستقل از کوییز و آزمون تمرینی) باید از یک منبع canonical در امور کلاس ثبت شوند؛ نوع آزمون، تاریخ، ساعت شروع و مکان دقیق حفظ شود و ساعت پایانِ اعلام‌نشده حدس زده نشود. در ربات، جدول کامل به تفکیک میان‌ترم/پایان‌ترم و وضعیت گذشته/پیش‌رو، بخش امتحان‌های پیش‌رو تا ۱۰ روز در برنامه روزانه و یادآوری مستقل برای همهٔ دانشجویان مشمول در ۱۶۸، ۲۴ و ۱۲ ساعت قبل الزامی است. آزمون‌های گذشته آرشیو می‌مانند و یادآوری‌های سپری‌شده بازپخش نمی‌شوند. انتشار جدول اطلاع‌رسانی باید به تفکیک نوع و revision، بدون ارسال تکراری، از همان renderer و منبع اصلی باشد.
- کوییزهای برنامهٔ ترم ۷ فقط از session metadata در `classops_term7_syllabus.php` و دادهٔ همان طرح درس ساخته می‌شوند؛ برچسب کوییز و رخداد مستقل در همان source، timeline و daily notification برای گروه canonical یکسان است و تقویم موازی ممنوع است.
- داشبورد عملیاتی مالک از `public_html/admin/` و `public_html/api/admin_api.php` استفاده می‌کند؛ این مسیر فقط summary/health/status/linkهای مدیریتی را با auth مشترک مالک نمایش می‌دهد و نباید به پنل موازی برای عملیات تخصصی مثل خرید، فرم، منابع، فایل، paste، HTML uploader یا نوید تبدیل شود. عملیات تخصصی باید در route خودش بماند و `/admin/` فقط ورود سریع و وضعیت عملیاتی بدهد.
- تنظیم‌های ظاهر سراسری سایت، مثل روشن/خاموش‌کردن سوایپ نوار پایین، از بخش «ظاهر سایت» در `/admin/` مدیریت می‌شوند و state پایدارشان باید در `auth/meta.json` و helperهای `auth_store.php` بماند؛ نه در HTML ثابت، localStorage یا فایل deploy-replaced.
- Storage: داده‌های پایدار باید در مسیرهای ذخیره‌سازی مشترک نگه‌داری شوند؛ نه در فایل‌های موقتی جایگزین‌شونده در Deploy.
- برنامه نسخه‌دار ترم ۷، assignment گروه‌های ۱..۱۰ و ۱۱..۱۸ و وضعیت هفتگی تأیید رزرو غذا فقط در `public_html/api/academic_term7.php` و storage خصوصی `academic/term7-1405-1406.json` نگه‌داری می‌شوند. گروه ترم ۶ یا متن/OCR PDF نباید عضویت ترم ۷ را بسازد. تنها external CTA مجاز این قابلیت URL ثابت سامانه غذای TUMS از همان config است؛ کلیک URL تأیید رزرو نیست.
- هسته canonical مرکز عملیات کلاس در قرارداد `classops-v1` و فایل‌های `public_html/api/classops_*` است. state آن فقط در storage مستقل `classops/store.json` با persistence اتمیک/fail-closed، revision افزایشی، optimistic concurrency و mutationهای idempotent نگه‌داری می‌شود. این state نباید با bot link، صف delivery، notification، payment یا Term 7 یکی شود. تا ساخت صریح مرحله Delivery، هیچ وضعیت ClassOps مجوز ارسال Telegram/Bale/گروه/کانال نیست و readهای ClassOps حق بازنویسی storage ندارند. قرارداد کامل در `docs/CLASSOPS_FOUNDATION.md` است.
- رابط runtime امور کلاس در Telegram/Bale از router صریح `bot_runtime/dent_bot/feature_router.py` وارد `classops_ui.py` می‌شود؛ Home/Admin مشترک در `classops_shell.py` و flowهای create/edit مالک در `classops_owner_workflows.py` هستند. featureها حق monkey-patch کردن `DentBotApp`، `runtime` یا rendererهای import‌شده را ندارند و entrypointهای Telegram/Bale نباید به ترتیب installerها وابسته باشند؛ compatibility callbackهای قدیمی فقط باید در ingress canonical ترجمه شود.
- جستجوی سراسری سایت از `public_html/api/search_api.php` + `public_html/api/search_store.php` استفاده می‌کند و فقط عنوان منابع/جزوات و دروس/جلسات آزمونِ همان cohortِ مجاز کاربر را index می‌کند؛ ورودی آن باکس جستجو در هدر shared است (`shell.js`). برای غیرمالک cohort همیشه از خود حساب خوانده می‌شود (نه از query صفحه) و نتیجه نباید به صفحه‌های بازنشستهٔ `/notes/`، `/resources/` و `/dis-request/` لینک بدهد. این مسیر باید auth و مرز cohort را enforce کند و نباید به منبع داده موازی یا فهرست‌کردن state حساس تبدیل شود. mapping توکن notes باید با `notes_curriculum_store_for_cohort` هم‌خوان بماند.
- زمان افزوده‌شدن هر مجموعه آزمون باید با فیلد ISO-8601 `addedAt` در تعریف همان مجموعه ثبت و از API آزمون‌ها منتشر شود؛ آزمون‌های داخل مجموعه نیز باید `addedAt` صریح یا زمان ارث‌برده از مجموعه داشته باشند. ترتیب «جدیدترین آزمون‌ها» فقط از این timeline محاسبه می‌شود و نباید به ترتیب آرایه/فایل متکی باشد. مجموعه‌های قدیمی فقط از index پایدار `public_html/api/exams_catalog_timeline.php` backfill می‌شوند و `scripts/check_exam_catalog_timeline.php` باید نبود زمان در مجموعه/آزمون جدید را در CI رد کند.
- **همگامی قطعی فهرست آزمون‌ها:** هر مجموعه آزمون قابل‌نمایش در کاتالوگ `/exams/` و بخش «آزمون‌های جدید»، باید از همان دادهٔ catalog و از طریق نگاشت canonical `examCourseSlugs` در `public_html/api/dentistry_curriculum.php` در واحد/ترم مربوط، یا از طریق `dent_dentistry_exam_reference_specialties()` در بخش رفرنس‌ها نیز قابل‌دستیابی باشد. افزودن course جدید بدون تعیین این نگاشت ممنوع است؛ نباید برای Home، آزمون‌های تمرینی و صفحهٔ ترم لیست مستقل یا شناسهٔ تکراری ساخت. تست سراسری `scripts/test_exam_catalog_navigation_sync.php` باید در CI هر مجموعهٔ منتشرشدهٔ بدون مسیر navigation را رد کند و برای موردهای جدید، counts و پیوند دقیق واحد بررسی شود.
- تجربه فعال آزمون در `public_html/assets/site/scripts/exam-quiz.js` و `exam-quiz.css` shared است و باید برای همه cohortها حالت تمرکز، نوار وضعیت/ذخیره، نقشه کامل سؤال‌ها و مرور نهایی پیش از ثبت را حفظ کند؛ این اجزا نباید در صفحه‌های آزمون یا cohortهای مختلف fork شوند. زمان آزمون اختیاری و config-driven با `durationMinutes`/`timeLimitMinutes` است و ارسال خودکار فقط با `autoSubmitOnExpiry` صریح مجاز است؛ در نبود زمان محدود، UI باید زمان سپری‌شده را نمایش دهد و وضعیت ذخیره آفلاین/روی دستگاه را صادقانه اعلام کند.
- درخواست‌های shared کاتالوگ، درس، bootstrap و ذخیرهٔ آزمون باید timeout محدود داشته باشند؛ خطای شبکه/timeout نباید صفحه را بی‌نهایت در حالت loading نگه دارد و bootstrap آزمون باید امکان «تلاش دوباره» و بازگشت امن به فهرست را نمایش دهد.
- ابزارهای مطالعه داخل سؤال (یادداشت، هایلایت، گزینه خط‌خورده و دفترچه اشتباهات)، تاریخچه تلاش‌ها و تحلیل مبحثی کارنامه باید در همان `exams/store.json` و رکورد مشترک آزمون با مرز participant/cohort ذخیره شوند؛ localStorage فقط draft/fallback همگام‌نشده است و نباید منبع حقیقت موازی شود. `reportsByUser` برای سازگاری کارنامه جاری می‌ماند و `attemptsByUser` تاریخچه append-only محدود را نگه می‌دارد؛ ریست کارنامه جاری نباید تاریخچه تلاش یا داده مطالعه را حذف کند. سؤال‌های جدید برای تحلیل بهتر باید تا حد امکان `topic` و `optionRationales` ساخت‌یافته داشته باشند. خلاصه و پاک‌سازی کنترل‌شده ابزارهای مطالعه هر کاربر باید در پنل اختصاصی همان کاربر برای مالک در دسترس باشد، اما پاک‌سازی ابزار مطالعه نباید کارنامه یا تاریخچه تلاش را حذف کند.
- سؤال‌های بالینی/تصویری باید در همان قرارداد shared بانک آزمون با فیلدهای اختیاری `difficulty`، `case`/`caseContext` و `media` تعریف شوند؛ `media` فقط URL داخلی یا HTTPS با `alt` توصیفی دارد و viewer زوم/چرخش نباید مسیر آپلود یا storage موازی بسازد. آزمون‌ساز شخصی فعلاً جلسه تمرینیِ client-side از بانک همان آزمون است و فقط با فیلتر مبحث/سختی/وضعیت، حالت آموزشی را محدود می‌کند؛ نباید پاسخ یا کارنامه سنجشی رسمی را تغییر دهد یا سؤال‌های cohort دیگر را وارد کند. پیشنهاد مرور بعدی نیز فقط از topic breakdown، دفترچه اشتباهات و سابقه همان participant/cohort استخراج می‌شود.
- چون صفحه‌های آزمون به‌صورت catalog-generated و پرتعداد ساخته می‌شوند، assetهای shared `exam-quiz.css`، `exam-quiz.js` و `exam-bootstrap.js` در `.htaccess` باید با `no-cache/must-revalidate` سرو شوند تا انتشار UI به بازنویسی صدها HTML و عبور از guard دیپلوی گسترده نیاز نداشته باشد؛ URL versioned صفحات همچنان حفظ می‌شود.
- مرورگر نسخهٔ کوچک‌شدهٔ سه اسکریپت بزرگ را می‌گیرد، نه خود آن‌ها را: `exam-quiz.min.js` (از راه `exam-bootstrap.js`) و `account.partN.txt` و `chat.partN.txt` (از راه `load-parts.js`). بعد از هر تغییر در `exam-quiz.js`، `account.js` یا `chat.js` باید `scripts/build_browser_parts.cjs` اجرا شود؛ CI با `--check` نسخهٔ کهنه را رد می‌کند. دلیل: شبکهٔ بیرون سرور ممکن است هر اتصال را پس از حدود ۳۲ کیلوبایت قطع کند؛ به همین دلیل nginx هم برای هر اتصال فقط یک پاسخ می‌دهد و هر فایل ضروری صفحه، از جمله فونت و تصویر، باید پس از فشرده‌سازی زیر ۲۸ کیلوبایت بماند.
- برنامه پایان‌ترم هر ورودی باید به‌صورت cohort-driven در curriculum مشترک index شود و حداقل تاریخ شمسی نمایشی، `startsAt` و `expiresAt` استاندارد داشته باشد. تاریخ یک درس باید از همان metadata مشترک زیر نام درس در `/exams/` و `/notes/` نمایش داده شود. اعلان آزمون‌های خانه ابتدا فقط دو مجموعه جدید بر اساس `addedAt` را انتخاب می‌کند و سپس مواردی را که `expiresAt` آن‌ها گذشته حذف می‌کند؛ آزمون قدیمی‌تر نباید جای مورد منقضی‌شده backfill شود. صحت تاریخ‌ها، مرز cohort و انقضای پایان روز باید با `scripts/check_term6_final_exam_schedule.php` در CI و validation دیپلوی کنترل شود.
- اعلان‌های Web Push از `public_html/api/push_api.php` + `public_html/api/push_store.php` استفاده می‌کنند؛ کلید VAPID و اشتراک‌ها در storage مشترک `push/` می‌مانند و ارسال push فقط باید از همان مسیر dispatch اعلان‌های مشترک (`notifications_dispatch_push_if_needed` در `notifications_store.php`) عبور کند، نه queue/auth موازی. فعال/غیرفعال‌سازی فقط با اجازه مرورگر و از پنل حساب کاربر (`push.js`) است و `sw.js` باید handlerهای `push`/`notificationclick` را داشته باشد.
- PWA: `manifest.webmanifest` و `sw.js` فعال هستند و باید سازگار بمانند. `sw.js` برای navigationها network-first همراه navigation preload و سقف انتظار محدود است و علاوه بر STATIC_CACHE یک PAGE_CACHE نسخه‌دار نگه می‌دارد تا صفحات قبلاً بازدیدشده آفلاین یا هنگام stall شبکه سریع باز شوند؛ مقصدهای همان‌مبدأ نوار پایین باید پس از render به‌صورت non-blocking در PAGE_CACHE گرم شوند و navigation دارای cache سالم حداکثر پس از grace کوتاه زیر ۷۵۰ میلی‌ثانیه همان shell را نمایش دهد، درحالی‌که revalidate شبکه در پس‌زمینه کامل می‌شود. assetهای same-origin از نوع CSS/JS برای جلوگیری از توقف رابط در هر جابه‌جایی از STATIC_CACHE با stale-while-revalidate سرو می‌شوند؛ runtimeهای سراسری `pwa.js`، `shell.js`، `core.css` و `theme.css` حتی وقتی HTML قدیمی query منسوخ دارد باید از نسخه canonical همان worker پاسخ داده شوند. نصب asset و فعال‌شدن worker باید در پس‌زمینه و بدون reload اجباری صفحه انجام شود و انتشار canonical باید با تغییر `APP_VERSION` cache نسخه‌دار را بازسازی/پاک کند. هیچ اعلان، بنر یا toast مربوط به «نسخه جدید وب‌اپ» در UI مجاز نیست؛ چرخهٔ بروزرسانی باید کاملاً silent باشد و CSS سراسری نیز بنر احتمالی تزریق‌شده توسط runtime قدیمی را تا takeover worker مخفی کند. پاسخ APIهای حساس، به‌خصوص آزمون‌های پولی و داده‌های حساب، نباید برای آفلاین کش شوند.

## 3) هویت و احراز هویت (غیرقابل مذاکره)
- تنها منبع حقیقت هویت/نقش/session:
  - `public_html/api/auth_api.php`
  - `public_html/api/auth_store.php`
  - shared PHP session/bootstrap
- ایجاد auth یا identity موازی برای چت ممنوع است.
- `chat_api.php` نباید به منبع دوم auth تبدیل شود.
- `forms_api.php` هم باید از همین auth/session مشترک استفاده کند و نباید identity موازی برای کاربران سایت بسازد؛ فقط برای شرکت‌کننده مهمان، guest identity محدود به همان فرم مجاز است.
- حفظ نشست فعال کاربران در زمان تغییر و deploy اصل غیرقابل مذاکره است: تغییر قابلیت، cohort، config، cache، نسخه PWA یا storage نباید session cookie، session file، session save path، secret یا شناسه ورود کاربران فعال را حذف، rotate، overwrite یا نامعتبر کند.
- مدیریت نشست‌های ورود حساب از همان auth مشترک و مسیر `/account/devices/` انجام می‌شود: registry کمکی آن در `auth/active_sessions.json` فقط hash شناسه PHP session، شناسه عمومی نشست و metadata محدود دستگاه را نگه می‌دارد؛ loginهای جدید و نشست‌های legacy باید بدون خروج اجباری در آن ثبت شوند. لغو نشست از `auth_api.php` باید روی درخواست بعدی همان نشست enforce شود، اما خرابی/نبود registry نباید login یا session معتبر را از کار بیندازد.
- تغییرات غیرضروری برای یک قابلیت نباید از مسیر `auth_store` یا نرمال‌سازی persisted cohort/user عبور کنند؛ مخصوصاً read request نباید صرفاً به‌دلیل تغییر default/config باعث بازنویسی فایل کاربران، قفل طولانی auth یا خروج سراسری شود.
- timeout، خطای شبکه، پاسخ malformed و خطاهای موقت `5xx`/`401` از APIهای صفحه نباید در فرانت‌اند به logout قطعی، پاک‌کردن auth cache یا نمایش «نیازمند ورود» تبدیل شوند؛ logout فقط بعد از پاسخ معتبر endpoint canonical احراز هویت و تایید پایان واقعی session مجاز است.
- هر deploy که auth، bootstrap، session، storage، cohort normalization، PWA یا shared shell را لمس می‌کند باید قبل و بعد از انتشار با یک session موجودِ مالک و یک کاربر عادی smoke-test شود؛ حفظ همان cookie/session و دسترسی نقش‌ها شرط تکمیل deploy است، نه صرفاً `200` بودن صفحه عمومی.

## 4) قرارداد داده پایدار و همگام‌سازی (غیرقابل مذاکره)
- پیام‌ها، نمرات، حافظه کاربر و هر state پایدار باید بین local + live + deploy target همگام بمانند.
- منبع حقیقت نمرات فقط storage خصوصی سایت و helper مشترک
  `public_html/api/grades_store.php` است. Telegram و Bale نمره را با API امضاشده
  سایت می‌خوانند/می‌نویسند و نباید کپی authoritative یا cache پایدار نمرات روی
  VPS، SQLite ربات یا مرورگر بسازند.
- اتصال هویت ربات به حساب سایت با challenge کوتاه‌عمر سایت یا، فقط برای cohort
  اصلی کلاس، OTP ارسال‌شده به شماره verified و OTP-enabled همان حساب canonical
  مجاز است. رمز سایت فقط در سایت وارد می‌شود؛ OTP کلاس در چت خصوصی کوتاه‌عمر
  و غیرقابل‌ذخیره است. شناسه پلتفرم در storage سایت رمز می‌شود و API سرویس باید
  HMAC، timestamp و nonce ضد replay داشته باشد.
- `bot-onboarding-v1` یک پروفایل intake جدا از احراز حساب سایت است. تنها در
  آخرین مرحله و پس از Contact متعلق به همان حساب، OTP کوتاه‌عمر/یک‌بارمصرف
  همان زیرساخت سایت را برای اثبات شماره می‌گیرد. تنها استثنا شمارهٔ غیرایرانی در
  Telegram است: Contact متعلق به همان حساب (`contactVerified`) بدون OTP پذیرفته
  می‌شود، چون پیامک به آن نمی‌رسد؛ شمارهٔ ایرانی و Bale همیشه OTP می‌خواهند. این OTP حق ساخت session، لینک
  حساب canonical یا دسترسی خصوصی ندارد؛ شماره، پروفایل و platform ID در
  `integrations/bot_links.json` رمز می‌شوند، OTP خام ذخیره یا log نمی‌شود و
  پروفایل بین Telegram/Bale فقط با HMAC شماره‌ای که در هر دو مستقل تأیید شده
  همگام می‌شود. این storage باید پیش از deploy از host روی لپ‌تاپ mirror شود.
- `bot_links.json` فقط source of truth هویت/link/onboarding/audit است. صف‌های
  پرداخت و اعلان به‌ترتیب در `bot_payment_deliveries.json` و
  `bot_notification_deliveries.json` با lock/generation مستقل نگه‌داری می‌شوند؛
  خرابی identity نباید workerهای service-to-service را پاک یا reset کند. هر JSON
  موجود ولی malformed باید fail-closed/503 شود و فقط نبود واقعی فایل با
  initialization صریح مجاز است. write باید temp + full-write + flush/fsync +
  decode/hash + atomic rename و previous generation تأییدشده باشد؛ truncate فایل
  فعال ممنوع است.
- کاتالوگ همین قرارداد ۷۵ مرکز علوم پزشکی دولتی و ۳۱ واحد علوم پزشکی دانشگاه
  آزاد را با فیلد صریح `system` نگه می‌دارد. پذیرش مراکز دولتی یکی از شش ترکیب
  نیمسال/نوع دوره است؛ برای واحد آزاد فقط `نیمسال اول` یا `نیمسال دوم` مجاز
  است و backend باید ناسازگاری دانشگاه/استان/نوع پذیرش را با خطای مشخص رد کند.
- فیلد الزامی `entryYear` بعد از دانشگاه و پیش از نیمسال قرار می‌گیرد و API فقط
  اعداد فارسی `۱۳۹۹` تا `۱۴۰۵` را می‌پذیرد (ورودی لاتین/عربی را پیش از اعتبارسنجی
  canonical می‌کند). پروفایل canonical اعضای کلاس دندانپزشکی تهران ۱۴۰۲ همیشه
  باید `entryYear=۱۴۰۲` داشته باشد و migration لینک‌های موجود نیز همین مقدار را
  همگن کند.
- احراز اعضای کلاس داخل همان `integrations/bot_links.json` و auth canonical
  سایت می‌ماند. claim دستی/نامی غیرفعال است؛ مسیرها فقط OTP حساب canonical یا
  login سایت هستند. حساب مفقود با User موازی ربات جایگزین نمی‌شود و تا تکمیل
  لینک هیچ بخش خصوصی ربات باز نیست. migration نسخه ۲ pendingهای قدیمی را رد
  می‌کند و approval قدیمی را فقط در صورت وجود link قطعی به تاریخچه منتقل می‌کند.
- وجود یک mapping معتبر در `integrations/bot_links.json` که به یک user canonical
  موجود resolve می‌شود، خودِ تعریف «حساب متصل» است. metadataهای نسل ایجاد اتصال
  مانند `authVersion`، `authMethod` و `authCompletedAt` حق ندارند mapping موجود را
  از access، شمارش اتصال، reminder، audience یا سرویس‌های عادی ربات حذف کنند؛
  مسیر ساخت mapping جدید همچنان فقط OTP حساب canonical یا login امن سایت است.
  هیچ مسیر runtime نباید بین mappingهای موجود بر اساس نسل ایجاد آن‌ها تفاوت رفتاری
  ایجاد کند.
- نگاشت حساب سایت به اکانت Telegram/Bale دائمی و یک‌به‌یک است: تأیید امن سایت
  و OTP کلاس حق حذف یا جایگزینی نگاشت قبلی را ندارند و در تعارض
  باید fail-closed شوند. فقط عملیات صریح owner-only با دلیل ثبت‌شده می‌تواند
  نگاشت را اضافه، عوض یا حذف کند. پروفایل در «حساب من» فقط‌خواندنی است؛ هر
  ویرایش یک request رمز‌شده و pending است و فقط approval مالک آن را اعمال می‌کند.
- همه تاریخ‌های کاربرمحور ربات‌ها، از اعلان و نوید تا مهلت challenge و گزارش
  deploy، باید با timezone تهران و قالب شمسی صریح مانند
  `ساعت ۱۵:۳۴ شنبه ۱۴۰۵/۶/۷` نمایش داده شوند؛ ISO-8601 فقط machine-only است و
  `<tg-time>` نباید جای نمایش شمسی قطعی را بگیرد. لیست تکالیف نوید در Telegram
  جدول Rich Text محدود و escapeشده از snapshot canonical سایت است.
- محصولات پرداختی ربات مستقل از کاتالوگ سایت و در SQLite خصوصی VPS هستند.
  `/product` و `/payform` باید wizard تعاملی عنوان، مبلغ، توضیح، پیش‌نمایش و
  انتشار را باز کنند؛ فقط checkout snapshot ذخیره‌شده را برای ساخت سفارش و
  استفاده از callback/verify درگاه موجود سایت به API امضاشده می‌فرستد.
- محصولات و لینک‌های پرداخت Telegram و Bale مستقل از کاتالوگ و collectionهای
  سایت‌اند و فقط در SQLite خصوصی ربات روی VPS تعریف و مدیریت می‌شوند؛ ربات
  نباید هیچ فهرست محصول یا فرم پرداخت سایت را mirror یا نمایش دهد. فهرست و
  مدیریت محصول ربات نباید به relay وابسته باشد. فقط هنگام checkout، snapshot
  ذخیره‌شده محصول شامل ref تصادفی، عنوان، توضیح، مبلغ و idempotency key از API
  سرویس HMACشده به سایت ارسال می‌شود؛ callback کاربر حق تعیین مبلغ ندارد. سایت
  بدون افزودن محصول به کاتالوگ، سفارش generic با source=`bot-offer` می‌سازد و
  فقط درگاه، callback، verify، هویت پرداخت‌کننده و وضعیت سفارش را authoritative
  نگه می‌دارد. موفقیت فقط پس از verify موجود سایت معتبر است.
- سه action کاربری `createBotPayment`، `paymentStatus` و
  `paymentProductStatesV2` برای پروفایل عمومیِ غیرکلاسی که Contact و OTP آن
  تأیید شده نیز مجازند و نباید اتصال حساب سایت بخواهند. هویت پرداخت این مسیر
  فقط کلید opaque مبتنی بر HMAC موبایل تأییدشده است؛ شماره دانشجویی اختیاری
  و خوداظهاری حق دسترسی به سفارش نمی‌دهد. مسیر برگشت نتیجه فقط همان platform
  ID رمز‌شده است و account link محسوب نمی‌شود. تمام actionهای خصوصی دیگر و
  گزارش‌های مالی مالک همچنان proof احراز canonical می‌خواهند.
- Deploy نباید باعث wipe/reset/fork/desync داده شود.
- تنها نسخه داده نباید در فایل‌های deploy-replaced یا temp runtime نگه‌داری شود.
- هر تغییر در storage/sync/backup/restore/migration/deploy باید continuity تاریخچه پیام و داده را حفظ کند.
- منبع حقیقت داده در زمان deploy، shared production storage روی VPS ایران است. release gate canonical باید پیش از هر mutation اعتبار داده و backup/rollback ورودیِ قابل‌تأیید را روی VPS بررسی/ایجاد کند؛ صحت production نباید به mirror لپ‌تاپ وابسته باشد.
- snapshot یا mirror محلیِ ignoreشده فقط recovery evidence است و هرگز source of truth یا ورودی deploy به shared storage نیست. deployer canonical حق copy/delete/replace کردن `/srv/dentistry1402/shared/storage` یا `/srv/dentistry1402/shared/server-only` را ندارد.
- deploy production سایت یک release کد-only و immutable از exact SHA است، نه FTP/file-delta از لپ‌تاپ. کنترل‌های legacy مانند `-AllowLargeDeploy`، `-FullSync` و `host_last_deploy*` فقط متعلق به tooling بازنشسته‌اند و نباید رفتار release canonical را کنترل کنند.
- داده‌های فرم‌ساز جدید باید در storage مشترک `forms/store.json` بماند و داده‌های قبلی DIS در `dis_request/store.json` یا نظرسنجی‌های قدیمی chat بدون migration صریح حذف/بازنویسی نشوند.
- داده‌های خرید/سفارش باید در storage مشترک `payments/store.json` بماند و deploy نباید سفارش‌ها، آیتم‌ها، کدهای تخفیف یا تاریخچه پرداخت را reset کند.
- تصاویر آپلودی کالاهای بخش خرید باید در storage مشترک `payments/uploads/` بمانند و نباید با فایل‌های deploy-replaced یا مسیرهای temp جایگزین شوند.
- داده‌های مرکز آپلود و pastebin باید در storage مشترک `content_tools/store.json` بماند؛ metadata لینک‌ها و وضعیت فایل‌ها در همین storage نگه‌داری می‌شود و deploy نباید فایل‌ها، pasteها، شمارنده دانلود/بازدید یا وضعیت لینک‌ها را reset کند. باینری فایل‌های جدیدِ مرکز آپلود باید از workflow مشترک `/files/` و `content_tools_api.php` روی هاست دانلود ذخیره شوند و `content_tools/uploads/` فقط برای فایل‌های legacy/local fallback باقی می‌ماند.
- داده‌های آپلودر HTML باید در storage مشترک `html_uploader/store.json` بماند و فایل‌های HTML فقط در `html_uploader/pages/` نگه‌داری شوند؛ deploy نباید لینک‌ها، فایل‌ها، شمارنده بازدید یا وضعیت فعال/مخفی/حذف‌شده‌ی آن‌ها را reset کند.
- کلید VAPID و اشتراک‌های Web Push باید در storage مشترک `push/` بمانند (`push/vapid.json` و `push/subscriptions.json`)؛ deploy نباید این کلید یا اشتراک‌های کاربران را reset/wipe کند، چون از دست رفتن کلید VAPID یعنی باطل‌شدن همه subscriptionهای فعلی. جستجوی سراسری state پایداری نمی‌سازد و فقط از storage موجود notes و کاتالوگ آزمون می‌خواند.
- داده‌های منابع/جزوات قابل مدیریت و state دانشجویی/عملیاتی همان منابع باید در storage مشترک `notes/` بماند؛ برای ۱۴۰۲ در `notes/1402_terms.json`، برای ۱۴۰۳ در `notes/1403_terms.json`، برای ۱۴۰۴ در `notes/1404_terms.json` و برای پروتز ۱۴۰۲ در `notes/prosthesis_1402_terms.json`. این state شامل کارت‌ها، علاقه‌مندی‌ها، اخیراً دیده‌شده‌ها، درخواست منبع، گزارش لینک خراب، وضعیت رسیدگی و نسخه‌بندی فایل/لینک است. Deploy نباید کارت‌ها، ترم‌ها یا stateهای اضافه/ویرایش/حذف‌شده مالک، نماینده مجاز یا کاربر همان cohort را با seed یا HTML قدیمی برگرداند.
- داده‌های چت پروتز باید جدا در `prosthesis_1402/chat/` بماند و داده‌های نمرات پروتز باید جدا در `grades/prosthesis_1402_grades.csv` و `grades/prosthesis_1402_meta.json` بماند؛ deploy نباید این state را با `chat/` یا `grades/grades.csv` دندانپزشکی قاطی یا جایگزین کند.
- seed/backfill فقط هنگام نبود کامل فایل storage مجاز است. بعد از ساخته‌شدن فایل storage، migration یا backfill نباید حذف‌ها و ویرایش‌های مالک را با داده پیش‌فرض جایگزین کند مگر migration صریح و تاییدشده داشته باشد.
- گزارش موفقیت کاذب ممنوع است: اگر داده فقط local یا cache است، موفقیت اعلام نشود.

## 4.1) قرارداد هاست دانلود منابع
- هاست دانلود جداگانه‌ی سایت برای منابع/جزوات، فایل‌های حجیم آموزشی و فایل‌های مرکز آپلود مالک استفاده می‌شود؛ نه برای چت، دیتابیس، session، storage اصلی سایت یا state عملیاتی.
- دامنه‌ی هاست دانلود منابع: `dl.dentistry1402tums.ir`
- هاست فنی/FTP/cPanel این سرویس فعلاً `cpdl1.mihanbank.com` روی پورت `21` برای FTP و `2082` برای cPanel است و ممکن است قبل از resolve شدن دامنه‌ی عمومی، از همین host استفاده شود.
- مسیر وب قابل‌انتشار این هاست دانلود از `public_html/` سرو می‌شود؛ بنابراین upload فایل‌های resource باید داخل `public_html/` همین اکانت انجام شود، نه ریشه‌ی home.
- مشخصات دسترسی هاست دانلود باید فقط از فایل محلیِ ignoreشده‌ی `.codex-local/mihan-download-host.json` خوانده شود تا secret وارد Git نشود.
- استفاده از هاست دانلود برای مسیرها/داده‌های مرتبط با `notes/resources` و باینری فایل‌های `files/upload-center` مجاز است. metadata و state عملیاتی این دو قابلیت باید همچنان در storage اصلی سایت بماند.
- برای آپلودهای جدید `notes/resources` و `files/upload-center`، مسیر پیش‌فرض باید chunk محدود و stream-to-FTP باشد: مرورگر هر chunk را با بدنه‌ی متنی base64url به API مشترک می‌فرستد، API فقط همان chunk را در حافظه decode می‌کند و بلافاصله به‌صورت part مستقل token-scoped روی هاست دانلود می‌نویسد؛ gateway داخلی هاست دانلود partها را همان‌جا assemble و rename می‌کند. به FTP resume/append تکیه نشود، چون همه سرورها `REST+STOR` را درست اجرا نمی‌کنند. ساخت فایل کامل، `$_FILES`، staging در storage/temp هاست اصلی و fallback آپلود یک‌جای فایل روی هاست اصلی ممنوع است. progress فقط بعد از تأیید اندازه و rename نهایی روی هاست دانلود به `100%` می‌رسد.
- `chat`, `grades`, `forms`, `payments`, `content_tools`, `html_uploader`, `paste`, احراز هویت، دیتابیس و هر state پایدار دیگر نباید به هاست دانلود منتقل شوند.
- قبل از هر upload به هاست دانلود، باید از همه‌ی فایل‌های منبعِ قابل‌انتقال یک بکاپ محلی منظم در `D:\Arian's Documents\Lessons-Works-Projects\AI-Dev\DL-Dentistry1402TUMS` ساخته/به‌روزرسانی شود.
- ساختار بکاپ محلی و ساختار آپلود روی هاست دانلود باید cohort-driven و مطابق چینش سایت باشد؛ حداقل با تفکیک `1402`, `1403`, `prosthesis-1402` و term/archive مناسب.
- فایل‌های منابع در بکاپ محلی و روی هاست دانلود باید تا حد ممکن با نام فارسیِ خودِ کارت/منبع در سایت ذخیره شوند، نه با نام عددی یا opaque token؛ فقط در صورت تعارض/کاراکتر نامعتبر suffix محدود مجاز است.
- لینک‌های منابع بعد از انتقال باید فقط برای کارت‌های resource/notes عوض شوند و این تغییر نباید به state storageهای دیگر سرایت کند.
- فایل‌منیجر داخل سایت فقط مجاز است ریشه‌های cohort-driven منابع (`1402`, `1403`, `prosthesis-1402`) را نشان دهد/مدیریت کند و نباید به ابزار عمومی دسترسی به مسیرهای نامرتبط هاست دانلود تبدیل شود.
- اگر DNS یا FTP/HTTP هاست دانلود در لحظه در دسترس نبود، فقط بخش backup/manifest محلی انجام شود و upload یا تغییر لینک با موفقیت کاذب گزارش نشود.

## 5) قرارداد مدیریت قابلیت‌ها و پنل کاربر
- هر قابلیت/آپشن جدید سایت که state، دسترسی، داده کاربر یا عملیات مدیریتی دارد باید همزمان از نظر نیاز به مدیریت در پنل مالک و صفحه اختصاصی پنل هر کاربر بررسی شود.
- اگر قابلیت جدید به سطح کاربر مربوط است، کنترل مشاهده/ویرایش/حذف آن باید در پنل اختصاصی همان کاربر برای مالک اضافه شود؛ نه فقط در لیست کلی یا API خام.
- عملیات مدیریتی سراسری هر قابلیت باید در صفحه همان قابلیت انجام شود؛ پنل کاربر فقط محل مدیریت داده همان کاربر است. مثلا import/delete/reset گروهی نمرات در `/grades/` است، نه در پنل حساب کاربر.
- قابلیت‌های گروهی یا پرخطر مثل import، حذف سراسری یا reset باید end-state قابل مشاهده، تایید صریح و پیام موفقیت غیرکاذب داشته باشند.
- اعلان‌های کاربرمحور، پیام‌های سراسری/ورودی‌محور و آلارم‌های قابلیت‌هایی مثل نوید باید از ماژول shared اعلان‌ها (`public_html/api/notifications_api.php` و `public_html/api/notifications_store.php`) عبور کنند؛ اعلان ad-hoc و صفحه‌محور که state خوانده‌/نخوانده را خارج از این مسیر نگه دارد مجاز نیست.
- اگر اعلان shared قابلیت زمان‌بندی، پیامک، حذف سراسری، وضعیت مشاهده‌کنندگان/ندیده‌ها، snooze، digest روزانه، reminderهای فرم/پرداخت یا preferenceهای نوع اعلان بگیرد، همین stateها هم باید در همان storage و API مشترک اعلان‌ها بمانند و برای SMS فقط از سرویس/تنظیمات مشترک `auth_store` استفاده شود؛ queue، snooze-state، digest-state یا read-state موازی برای هر صفحه/قابلیت مجاز نیست.
- Exam Reminder رفتاری و خودکار بازنشسته است: بازشدن، نیمه‌کاره‌ماندن، Resume، inactivity و سوال نشان‌دار آزمون نباید در login، page load، summary/list، cron، Web Push یا adapterهای Telegram/Bale اعلان بسازد. کلید legacy `examReminders` فقط باید بدون خطا نادیده گرفته شود؛ Progress، Resume، flags، study state و history خود آزمون مستقل و سالم می‌مانند.
- Telegram و Bale فقط adapter اعلان مشترک سایت هستند. متن، snapshot مخاطبان، CTA داخلی و زمان خواندن باید از `notifications_store.php` بیاید؛ ربات نباید feed یا seen-state موازی بسازد. ارسال موفق پیام proof of read نیست و مشاهده فقط پس از اقدام صریح کاربر در API سایت ثبت می‌شود.
- اصل دائمی «تأیید اعلان خصوصی در کانال»: هر یادآوری یا اطلاعیهٔ گروهی که به پیوی دانشجویان واجد شرایط در تلگرام/بله ارسال می‌شود، باید پس از تلاش واقعی برای تحویل، با یک پیام اطلاع‌رسانی به سبک تثبیت‌شدهٔ کانال همان کلاس همراه شود؛ در پیام کانال صریحاً به ارسال خصوصی، عنوان اطلاعیه و تأیید سادهٔ ارسال، بدون آمار عددی و جزئیات داخلی اشاره شود. عبارت «برای همه ارسال شد» فقط زمانی مجاز است که رسید موفقیت تمام اتصال‌های معتبرِ مشمول ثبت شده باشد؛ در صورت وجود خطا یا اتصال‌نداشتن، از ادعای ارسال به تمامی افراد خودداری شود؛ آمار تفصیلی، وضعیت پیام‌رسان‌ها و موارد ناموفق تنها در گزارش خصوصی مالک بماند و هیچ اطلاعات شخصی در کانال افشا نشود. تعیین مشمولین فقط از هویت canonical و دادهٔ واحد برنامهٔ درسی انجام شود؛ وضعیت ارسال باید با کلید idempotent و رسید پیام محافظت شود، از ارسال تکراری جلوگیری شود و پیام کانال با read-back تأیید گردد. این سیاست برای همهٔ اعلان‌های خصوصی گروهی آینده، شامل یادآوری آزمون‌ها و بخش‌ها، الزامی است؛ اعلان امنیتی یا تراکنشیِ مختص یک نفر در کانال بازنشر نمی‌شود.
- اصل دائمی «کانال اطلاع‌رسانی بدون قیمت فروش» (۱۴۰۵/۰۸/۱۴): هنگام انتشار دنت‌نوت، جزوه، بستهٔ آموزشی یا هر محصول پولی، پیام کانال فقط خبر کوتاهِ انتشار همان محصول و در صورت لزوم تأیید سادهٔ ارسال پیام خصوصی به مخاطبان واقعی است. درج هرگونه قیمت/مبلغ، تخفیف، تعرفه، جدول قیمت، لینک مستقیم خرید/پرداخت، دکمهٔ خرید یا متن تبلیغاتی فروش در کانال ممنوع است؛ جزئیات قیمت، لینک و دکمهٔ خرید فقط در پیام خصوصی دانشجویان واجد شرایط و مسیر فروش ربات ارائه شود. نمونهٔ مجاز: «📕 دنت‌نوت پایان‌بخش سلامت دهان عملی ۲ منتشر شد.» نمونهٔ ممنوع: «قیمت ۳۹٬۰۰۰ تومان؛ خرید از ربات». پیام اطلاعیه‌ای که مالک از کانال حذف کرده، بدون دستور صریح جدید هرگز بازنشر یا بازیابی نشود. این قاعده بر ارسال دستی، کمپین‌ها، اسکریپت‌ها و اعلان‌های خودکار آینده حاکم است و قاعدهٔ تأیید ارسال خصوصی را نقض نمی‌کند.
- تحویل اعلان به ربات فقط برای کاربری ممکن است که همان ربات را start و حساب سایت را به آن platform متصل کرده باشد. claim/ack تحویل باید owner-only، lease-based، محدود و idempotent باشد؛ CTA فقط از مسیر داخلی validateشده سایت به origin امن سایت تبدیل می‌شود.
- وضعیت اتصال تلگرام و بله در Account فقط از `integrations/bot_links.json` خوانده می‌شود و هر کاربر صرفاً mappingهای حساب canonical خودش را می‌بیند. قطع اتصال self-service باید POST و CSRF-protected و platform-scoped باشد؛ زیر یک lock ابتدا تحویل پایدار پیام امنیتی همان پیام‌رسان را بسازد، سپس فقط همان link را حذف و audit کند. worker پس از حذف mapping نیز باید با HMAC سرویس بتواند delivery را claim/ack کند، رسید محلی را پیش از ACK ثبت کند و پیام را فقط از Bot API همان platform بفرستد؛ استفاده از session شخصی تلگرام ممنوع است.
- در صفحه عمومی نوید، چون داده‌ها از اکانت مالک sync می‌شوند، هیچ وضعیت شخصی/مالک‌محورِ ارسال یا پاسخ تکلیف نباید به کاربران نمایش داده شود؛ فقط فیلدهای مشترک مثل تاریخ ایجاد، مهلت، متن توضیحات، پیوست‌ها و خلاصه تغییرات مجازند.
- دریافت عملیاتی پیوست‌های مشخص و مجاز نوید از CLI با `scripts/navid_attachment_downloader.php` انجام می‌شود؛ manifest فقط URL/شناسه/نام غیرمحرمانه دارد و downloader باید session رمز‌شده `navid_store` را بخواند، فایل را stream کند و هرگز credential یا cookie را در آرگومان، خروجی یا manifest نگذارد.
- هر قابلیت اعلان‌محور جدید باید علاوه بر لیست جزئیات، بازتاب واضح در UI مشترک هم داشته باشد: حداقل unread counter در ناوبری مرتبط و یک preview/banner کوتاه برای آخرین مورد خوانده‌نشده؛ صرف ذخیره شدن رکورد اعلان در backend کافی نیست.

## 6) قرارداد کوتاهی صفحه و تقسیم جریان‌ها
- هیچ صفحه‌ای نباید به یک صفحه بسیار بلند، اسکرول‌محور و انباشته از همه گزینه‌ها تبدیل شود.
- ترجیح طراحی این است که هر صفحه/فلو با سکشن‌بندی تخت، ردیف‌های پیوسته و سلسله‌مراتب تایپوگرافی طوری جمع شود که محتوای اصلی تا حد ممکن در حدود یک صفحه و در حالت قابل قبول حداکثر حدود ۱.۵ برابر ارتفاع viewport جا بگیرد؛ نه اینکه به صفحه‌ای با هزاران پیکسل ارتفاع شبیه مقاله تبدیل شود.
- برای کوتاه‌نگه‌داشتن صفحه، اولویت با تب، accordion، زیرصفحه، divider و مرحله‌های جداست؛ نه انباشتن کارت‌های مستقل، فشرده‌سازی افراطی، scale اجباری یا ریز کردن متن فقط برای حذف کامل اسکرول. اسکرول محدود و کنترل‌شده از به‌هم‌خوردن خوانایی بهتر است.
- اگر صفحه‌ای از `data-shell-reserve="self"` یا scroll داخلی اختصاصی استفاده می‌کند، باید reserve پایین معادل shell bottom-nav را داخل همان shell نگه دارد تا CTAها، آخرین آیتم‌ها و اکشن‌های انتهایی زیر نوار پایین نروند.
- اگر یک قابلیت گزینه‌های زیاد، تنظیمات چندمرحله‌ای یا عملیات مدیریتی متعدد دارد باید به تب‌ها، زیرصفحه‌ها، پنل‌های جدا یا wizard مرحله‌ای تقسیم شود.
- صفحه اصلی هر بخش باید فقط خلاصه، ورودی‌های اصلی و اقدام‌های پرتکرار را نشان دهد؛ جزئیات پیشرفته باید پشت مرحله/تب/صفحه اختصاصی همان قابلیت باشد.
- پنل حساب کاربری نباید محل تجمیع پنل‌های مستقل قابلیت‌ها شود. مدیریت هر قابلیت باید در صفحه همان قابلیت انجام شود؛ مثلا مدیریت آیتم‌های خرید در `/buy/` و مدیریت فرم‌ها در `/forms/`.
- فرم‌های طولانی باید از مسیر مرحله‌ای استفاده کنند: ابتدا اطلاعات هویتی/اصلی، سپس تنظیمات عملیاتی، سپس موارد تکمیلی/پیشرفته و ذخیره نهایی.

## 6.1) قرارداد همگانی‌سازی ورودی‌ها و شِل‌های مشترک
- هر تغییری در صفحه‌های اصلی، خانه‌ها، shell مشترک، ناوبری، ردیف‌های دسترسی، آپشن‌ها، ترتیب قابلیت‌ها، متن‌های مشترک یا فانکشن‌های عمومی باید برای همه ورودی‌های فعلی و آینده بررسی و تا حد ممکن همگام اعمال شود؛ مگر اینکه صریحاً گفته شود یک ورودی استثناست.
- برای ورودی‌های مختلف، تفاوت‌ها باید config-driven یا role-driven باشند، نه copy-paste جدا برای هر ورودی. اگر یک الگوی UI/UX یا فانکشن قرار است در `/app/` یا سطوح مشترک تغییر کند، مبنا این است که همه ورودی‌ها همان تغییر را بگیرند.
- اگر امروز فقط ۱۴۰۲ دندانپزشکی و ۱۴۰۲ پروتز وجود دارد، پیاده‌سازی نباید به همین دو ورودی hardcode شود؛ باید طوری نوشته شود که اضافه‌شدن ورودی‌های بعدی فقط با تنظیم/داده جدید ممکن باشد، نه بازطراحی موازی.
- entryها و ردیف‌های `/app/` برای منابع، فرم‌ها، نمرات، نوید و خرید باید از service catalog/feature flags همان cohort ساخته شوند؛ اضافه‌شدن cohort جدید نباید نیازمند copy-paste ردیف یا `data-main-student-only`/`data-prosthesis-only` جدید در HTML خانه باشد.
- هرجا تفاوت یک ورودی لازم است، مرز تفاوت باید دقیق و محدود بماند: auth/storage/state اختصاصی همان ورودی جدا بماند، اما دیزاین سیستم، layout pattern، naming logic و قابلیت‌های عمومی بی‌دلیل از هم واگرا نشوند.

## 6.2) قرارداد چندورودی و ایزوله‌سازی محیط‌ها
- این سایت می‌تواند چند ورودی/محیط/cohort ایزوله داشته باشد و کد باید همیشه با این فرض نوشته و بررسی شود؛ نه با فرض تک‌ورودی بودن سایت.
- هر ورودی باید context، state، storage، داده عملیاتی، نمرات، چت، دسترسی‌ها و تنظیمات اختصاصی خودش را فقط در مرزهای تعریف‌شده نگه دارد و نباید با ورودی دیگر قاطی، overwrite یا leak شود.
- shared routeها مثل `/app/`, `/chat/`, `/forms/`, `/grades/`, `/notes/`, `/exams/` وقتی برای چند ورودی استفاده می‌شوند باید با `cohort`/config/context درست کار کنند و نباید به‌اشتباه داده یا UI ورودی دیگری را نمایش دهند.
- تغییر در یک ورودی نباید باعث خرابی، تغییر ناخواسته، reset state یا به‌هم‌ریختگی مسیرها و دسترسی‌های ورودی‌های دیگر شود؛ مخصوصاً وقتی فایل shared، API مشترک یا shell مشترک تغییر می‌کند.
- اضافه‌کردن، حذف‌کردن یا غیرفعال‌کردن یک ورودی باید به‌صورت config-driven و محدود به همان ورودی باشد؛ نباید برای آن fork موازی غیرضروری از shell یا فایل‌بندی UI ساخته شود مگر با نیاز و تایید صریح.
- مالک سایت می‌تواند در همه ورودی‌ها دسترسی مدیریتی داشته باشد، اما این دسترسی نباید منجر به شکستن مرز داده و state بین ورودی‌ها شود.
- هر تغییر مرتبط با routing، auth، storage، navigation، panelها، shell مشترک یا cohort detection باید حداقل روی ورودی تغییرکرده و ورودی‌های دیگرِ متاثر retest شود تا مطمئن شوید ایزوله‌سازی محیط‌ها سالم مانده است.

## 7) قرارداد زبان/متن/RTL/Locale
- متن‌های UI باید UTF-8 سالم بمانند.
- متن فارسی در مرز native ویندوز/PowerShell/SSH نباید raw pipe شود؛ ابتدا باید به bytes استاندارد UTF-8 و سپس transport امنی مثل Base64 تبدیل و در مقصد decode شود. سالم بودن فایل source به‌تنهایی کافی نیست و round-trip فارسی، نیم‌فاصله و emoji باید تست شود. mojibake، replacement character و ردیف علامت سؤال blocker انتشار است.
- تاریخ و ساعت و اعداد کاربر-محور باید فارسی (`fa-IR`) نمایش داده شوند، مگر فیلد machine-only.
- برای فیلدهای فنی Latin-digit:
  - `data-digit-locale="latin"` یا `data-latin-digits="true"`
- الگوی bidi ناامن (به‌خصوص `unicode-bidi: plaintext`) فقط با توجیه صریح.
- پیش‌فرض امن بلوک‌های فارسی:
  - `direction: rtl`
  - `unicode-bidi: isolate`
- برای جلوگیری از زوم خودکار iOS/موبایل، همه‌ی `input`/`textarea`/`select`/`contenteditable` های قابل فوکوس باید در موبایل حداقل `16px` فونت داشته باشند؛ قانون مرکزی `core.css` نباید با CSS صفحه شکسته شود.
- قفل‌کردن zoom سراسری با `maximum-scale=1` یا `user-scalable=no` برای کل سایت مجاز نیست مگر نیاز اجرایی استثنایی و تاییدشده وجود داشته باشد؛ راه‌حل پیش‌فرض برای iOS همان رعایت حداقل `16px` در ورودی‌هاست.
- بعد از هر ویرایش متن UI/CSS باید اجرا شود:
  - `python scripts/check_text_integrity.py`

## 8) قرارداد کیفیت اجرا (desktop + mobile)
- قبل از اصلاح، باگ باید بازتولید شود (desktop و phone-size).
- فقط با حدس اصلاح نکنید؛ request/response و state transition واقعی بررسی شود.
- بعد از اصلاح، همان flow روی desktop و mobile retest شود.
- هر تغییر روی یک آپشن، دکمه، فرم، مسیر، فانکشن یا عملیات create/edit/delete باید علاوه بر flow اصلی، سناریوهای وابسته همان بخش هم تست شود تا همان تغییر باعث خرابی رفتارهای کناری نشود.
- هر تغییری که فایل/کد shared، shell مشترک، auth، API مشترک، utility مشترک، style مشترک یا route مشترک را لمس می‌کند باید از نظر رگرسیون در بخش‌های دیگر سایت هم بررسی شود؛ اگر جایی ممکن است تحت تاثیر باشد، باید صریحاً تست شود و فرضِ «احتمالاً نمی‌شکند» کافی نیست.
- قبل از اعلام اتمام، باید مطمئن شوید آپشن‌ها و فانکشن‌های دیگرِ مرتبط با تغییر خراب نشده‌اند؛ مخصوصاً جاهایی که از همان component، endpoint، state، storage یا helper مشترک استفاده می‌کنند.
- کیفیت mobile-first برای create-flow و core actionهای چت اجباری است.
- تست موقت چت/گروه/DM باید بعد از اعتبارسنجی cleanup شود.

## 9) جلوگیری از false-success
- toast موفقیت وقتی end-state خراب است ممنوع.
- conversation/group ایجادشده باید در لیست دیده شود و باز شود.
- UI/store/network state باید sync بمانند.
- پیام‌ها نباید گاتی/مخدوش/نامنظم شوند.

## 10) قرارداد تم و استایل
- از semantic tokenهای `public_html/assets/site/styles/core.css` استفاده شود.
- **زبان بصری «کلینیک» (تایید مالک، ۲۰۲۶-۱۱-۱۲؛ جایگزین «سرمه‌ای و برنج»)**: پوستهٔ سبزآبیِ یونیت دندانپزشکی (ریل/هدر)، زمینهٔ روشن کاغذ پاکت استریل، و امضای «نوار نشانگر اتوکلاو» برای پیشرفت: هر سؤال یک خانهٔ هاشور صورتی که پس از پاسخ تیره می‌شود (`--tape-*`)، روی صفحهٔ شروع آزمون، نوار جلسه و فهرست‌ها. tokenها در `public_html/assets/site/styles/brand-2026.css` (آخرین لایهٔ `theme.css`) برای روز و شب تعریف می‌شوند؛ نام‌های قدیمی `--brand-navy-*` (پوستهٔ سبزآبی) و `--brand-brass*` (تأکید/انتخاب) و `--shell-mark` (نشانگر روی پوسته) حفظ شده‌اند و رنگ جدید باید از همین tokenها بیاید، نه hardcode. برچسب/kicker بالای تیتر ممنوع است. صفحهٔ شروع آزمون مرحلهٔ «انتخاب حالت» ندارد: یک اقدام اصلی (شروع/ادامه) و حالت دیگر به‌صورت اقدام مستقیم کنارش. لوگوی ۱۴۰۲ الزامی و بدون تغییر می‌ماند.
- طراحی shared سایت باید تخت، محتوامحور و عمدتاً row/list-based باشد. قاب‌گذاری، سایه، blur، gradient تزئینی و border-radius بزرگ برای هر آیتم یا هر سطح ممنوع است؛ تفکیک پیش‌فرض با فاصله، divider، عنوان و تغییر وزن/رنگ متن انجام می‌شود.
- «card» در نام کلاس یا قرارداد داده الزام بصری به نمایش کارت نیست. در canvas اصلی صفحه، حتی محصول، فرم، آمار، میانبر و محتوای مستقل باید پیش‌فرض به سکشن یا ردیف تخت تبدیل شود و nested-card ممنوع است. surface شناور فقط برای overlay واقعی مثل modal/dialog/popover/dropdown، لایه امنیتی مستقل یا canvas رسانه/سند مجاز است؛ آن هم با شعاع و سایه محدود.
- قانون ضدکارت باید اجزای ریز را هم پوشش دهد: آیکن‌ها پیش‌فرض داخل مربع رنگی و گوشه‌گرد قرار نمی‌گیرند، فیلتر/تب به‌صورت pill/chip ساخته نمی‌شود، badge فقط برای status واقعی مجاز است، و اکشن‌های ردیف نباید هرکدام یک کارت یا کپسول مستقل بسازند. eyebrow/kicker تزئینی نیز نباید داخل کپسول رنگی تکرارشونده نمایش داده شود؛ این متن‌ها باید به نشانهٔ تحریری ساده یا در صورت تکراری‌بودن به حذف بصری تبدیل شوند. تفکیک با baseline، divider، فاصله، رنگ متن و accent خطی انجام می‌شود.
- دکمه‌های shared باید هندسه بالغ و کم‌اغراق داشته باشند: شعاع حداکثر `8px` برای کنترل عادی، بدون سایه و gradient تزئینی و بدون حالت pill؛ pill فقط برای status واقعی یا کنترل دودویی فشرده مجاز است. input/select/textarea نیز باید از همین هندسه تبعیت کنند. برچسب اکشن ضروری نباید با ellipsis سه‌نقطه شود و باید در عرض محدود wrap امن داشته باشد؛ ellipsis فقط برای دادهٔ متراکم غیرعملیاتی مثل نام فایل در جدول مجاز است.
- صفحات انتخاب منابع و آزمون باید از الگوی مشترک `catalog-simple-*` استفاده کنند: یک intro band آرام و بدون سایه، سپس ردیف‌های تخت با divider، آیکن فشرده و متن چندخطی خوانا. ساخت کارت/کپسول جدا برای label یا action این ردیف‌ها مجاز نیست.
- در دسکتاپ canvas باید از عرض واقعی نمایشگر استفاده مفید کند و محتوا را داخل ستون موبایلی یا کارت مرکزی باریک زندانی نکند؛ در موبایل همان ساختار سکشن/ردیف باید بدون قاب تو‌در‌تو، overflow افقی یا کوچک‌سازی متن بازچینش شود. هر تغییر shared بصری باید حداقل در عرض‌های `360px`، `768px` و `1280px` بررسی شود.
- صفحه خانه، منابع، آزمون‌ها، فرم‌ها، نمرات، حساب و ابزارهای مدیریت باید یک canvas پیوسته داشته باشند؛ entryها و رکوردها پیش‌فرض به شکل ردیف عمودی نمایش داده شوند. چت تنها بخش مجاز برای حفظ UX تلگرام‌مانند خودش است.
- صفحه خانه `/app/` (طراحی ۲۰۲۶، `home-2026.css`/`home-2026.js`) بر محور درگاه آزمون و پرداخت است، به این ترتیب:
  1. خوشامد و جستجو.
  2. کارت «ادامهٔ آزمون» از اشاره‌گر `dent1402-last-exam-v1`، که فقط موقعیت، شمارش‌ها، عنوان، cohort و کلید پیش‌نویس را دارد و پاسخ‌ها را نه. این کارت فقط وقتی دیده می‌شود که پیش‌نویس tab-scoped همان آزمون در همان cohort هنوز وجود داشته باشد.
  3. پنل «برنامهٔ کلاس و کارها» از `classops_api.php?action=upcoming-days` (هفت روز از امروز، از همان منبع ربات‌ها؛ خلاصهٔ هفتگی از شنبهٔ بعد شروع می‌شود) با لینک «همهٔ امور کلاس» به `/classops/`: برنامهٔ رسمی کلاس‌ها، امتحان‌ها و رویدادها، تکلیف‌ها و مهلت‌ها.
  4. «نمونه‌سؤالات امتحان‌ها»، محصول اصلی فروش: از کاتالوگ واقعی با تعداد سؤال و قیمت یا «فعال»، و لینک به صفحهٔ فروش درس.
  5. «درس‌ها، ترم به ترم» (تصمیم مالک ۲۰۲۶-۱۱-۱۲: آزمون‌های رفرنس‌به‌رفرنس از خانه حذف شدند؛ فروش اصلی میان‌ترم‌ها و نمونه‌سؤالات است): تب‌های ترم و برای هر واحد یک ردیف با تعداد سؤال، تعداد مجموعه، قیمت یا «فعال». پیش‌فرض، ترمِ تازه‌ترین مجموعهٔ نمونه‌سؤال است.
  6. تازه‌ها، دسترسی سریع cohort-driven و دایرکتوری مالک و دانشگاه.
  هر بخش داده‌محور در صورت خطا یا نبود داده پنهان می‌ماند و هیچ آمار یا محتوای ساختگی نمایش داده نمی‌شود. داده‌های همیاد فقط از حساب مالک می‌آیند و به دانشجو نمایش داده نمی‌شوند.
- در ردیف میان‌برهای اصلی `/app/`، `فرم‌ها` باید به‌صورت cohort-driven از service flag و route map نمایش داده شود و `آزمون‌ها` نباید با bottom-nav سه‌گزینه‌ای تکرار شود. دایرکتوری پایین صفحه فقط `ویژه مالک سایت` (صرفاً برای مالک) و `سایت‌های دانشگاه` را نگه می‌دارد؛ گروه‌های موازی `منابع ورودی‌ها` و `مسیرهای ورودی فعال` نباید دوباره ساخته شوند.
- نگاشت فونت (تایید صریح مالک، ۲۰۲۶-۱۱-۱۱): تیترها `Estedad` از طریق `--font-accent`، متن اصلی `YekanBakh` از طریق `--font-main`، و `AbarHigh` فقط برای لحظه‌های خاص نمایشی از طریق `--font-special` (مثل تیتر خوشامد خانه و نام رفرنس روی جلد کتاب‌ها). فایل‌های Estedad self-host در `public_html/fonts/` هستند (OFL). تغییر دوبارهٔ این نگاشت بدون تایید مالک مجاز نیست.
- انیمیشن‌ها و transitionهای جدید باید تا حد ممکن از motion tokenهای shared در `core.css` استفاده کنند و برای `prefers-reduced-motion` و `data-performance-mode="lite"` fallback مناسب داشته باشند؛ duration و easing پراکنده و hardcode فقط در استثنای موجه.
- از hardcode رنگ reusable روشن‌محور خودداری شود.
- صفحه‌ها و routeهای جدید، مخصوصاً ابزارهای مالک/آپلود/مدیریتی، باید برای هر دو تم `light` و `dark` با tokenهای shared طراحی شوند؛ ساختن surfaceهای dark-only یا light-only با رنگ‌های ثابت در route shared مجاز نیست مگر استثناء صریح و تاییدشده وجود داشته باشد.
- patch موضعی dark-mode با `!important` فقط در صورت اجبار.
- درصورت تغییر زبان طراحی و UI، فایل های semantic token هم آپدیت شوند.
- چون `theme.css` و `mature-flat.css` لایهٔ بصری مشترک صدها صفحه‌اند، باید در `.htaccess` با `no-cache/must-revalidate` سرو شوند تا انتشار اصلاح shared نیازمند بازنویسی انبوه HTML و شکستن guard دیپلوی نباشد؛ assetهای صفحه‌ای versioned می‌توانند immutable بمانند.
- وقتی قابلیت/آپشن جدید بر اساس پرامپت یا نیاز اجرایی اضافه می‌شود، متن UI نباید خود پرامپت، چرایی داخلی یا توضیح کار به Codex را برای کاربران سایت بازگو کند؛ فقط عنوان، label و راهنمای کوتاه کاربرمحور نمایش داده شود.
- بخش‌ها و کامپوننت‌های جدید سایت باید در کانتینر اصلی وسط‌چین باشند و متن‌های عنوانی/توضیحی آن‌ها به‌صورت پیش‌فرض وسط‌چین باشد، مگر اینکه ماهیت فرم، جدول یا لیست عملیاتی خلاف آن را لازم کند.
- ورودی حساب/ورود در routeهای shared غیرچتی باید در هدر بالا و داخل منوی بازشونده مشترک باشد؛ این منو فقط از state و actionهای canonical `Dent1402Auth` استفاده می‌کند و میانبرهای حساب، اعلان، نمرات، منابع، مدیریت مجاز، تم و خروج را بر اساس role/session نشان می‌دهد. این منوی سریع جایگزین صفحه کامل `/account/` نیست و صفحه حساب، تنظیمات، امنیت، اعلان‌ها و ابزارهای مدیریتی کاربر باید در route اختصاصی خود باقی بمانند. ساخت auth موازی یا logout مستقیم خارج از همین قرارداد مجاز نیست. در موبایل trigger حساب باید فشرده بماند و منوی آن بدون overflow یا پوشاندن کنترل‌های ضروری باز شود.
- ناوبری پایین shared (موبایل): برای کاربر دارای چت دقیقاً `خانه`، `آزمون‌ها` و `چت` (ترتیب دیداری RTL از راست به چپ)، و برای مهمان یا کاربر بدون چت فقط `خانه` و `آزمون‌ها`. «منابع» با تصمیم مالک (۲۰۲۶-۱۱-۱۲) از ناوبری پایین، منوی کناری، منوی حساب و میان‌برهای خانه بازنشسته شد، چون جزوه‌ها و منابع در ربات‌های تلگرام و بله ارائه می‌شوند. سایت یک درگاه میان‌بر برای آزمون‌ها، به‌خصوص نمونه‌سؤالات، و پرداخت است، نه مقصد اصلی؛ طراحی صفحه‌ها باید کاربرِ آمده از لینک ربات را سریع به آزمون یا پرداخت برساند. مسیرهای `/notes/` و `/resources/` برای لینک‌های قدیمی کار می‌کنند ولی در ناوبری تبلیغ نمی‌شوند. `حساب` در هدر است و `خرید` جایگاه ثابت در نوار پایین ندارد. ناوبری موبایل مستقل `/chat/` سه‌گزینه‌ای با ترتیب `خانه`، `آزمون‌ها` و `چت` می‌ماند. در دسکتاپ (≥۱۰۲۴px) به‌جای نوار پایین، منوی کناری سرمه‌ای shared (`renderSideNav`/`sideNavItems` در `shell.js`) از همان state و cohort مشترک ساخته می‌شود؛ `navItems` فقط قرارداد نوار پایین موبایل است. **اعلان‌ها فقط از ربات (تصمیم مالک ۲۰۲۶-۱۱-۱۲):** سایت هیچ اعلانی نشان نمی‌دهد: بنر بازشوی اعلان، badge اعلان روی آواتار، polling خلاصهٔ اعلان در `shell.js`، فهرست/تنظیمات اعلان و کارت اعلان مرورگر در `/account/` برای دانشجو بازنشسته‌اند؛ فقط فرم «ارسال اعلان» برای مالک (`canBroadcast`) می‌ماند. ارسال web push در `push_store.php` با `push_delivery_retired()` خاموش است و `push_api.php` ثبت اشتراک جدید را نمی‌پذیرد؛ کد و داده‌ها حذف نشده‌اند. کارت نصب PWA از خانه حذف شد و بنر نسخهٔ جدید نمایش داده نمی‌شود (به‌روزرسانی بی‌صدا). خانه بعد از سلام، «تازه‌ترین نمونه‌سؤال‌ها» را به ترتیب جدیدترین (ترتیب API) با دکمهٔ مستقیم «خرید» (paymentPath) یا «شروع» نشان می‌دهد؛ بخش تکراری «تازه‌ها» حذف شد و جستجوی خانه در موبایل پنهان است (جستجو در هدر). با تصمیم مالک (۲۰۲۶-۱۱-۱۲، سایت ربات‌محور) «نمرات»، «خرید» (فروشگاه عمومی `/buy/`) و «اعلان‌ها» از منوی کناری و منوی حساب حذف شدند و ردیف «دسترسی سریع» خانه (فرم‌ها، همیاد، نمرات، چت، حساب) و لینک همیاد/LMS در «سایت‌های دانشگاه» بازنشسته شد؛ این صفحه‌ها با لینک مستقیم (از ربات) کار می‌کنند ولی در ناوبری تبلیغ نمی‌شوند. منوی کناری: خانه، آزمون‌ها، چت (در صورت دسترسی)، فرم‌ها (در صورت فعال بودن سرویس)، حساب کاربری و برای مالک «مدیریت سایت».
- **قاعدهٔ بن‌بست ممنوع (مالک، ۲۰۲۶-۱۱-۱۲)**: هیچ صفحه‌ای در سایت و هیچ صفحه/پیامی در ربات‌های تلگرام و بله نباید بن‌بست باشد. در سایت، shell روی همهٔ صفحه‌ها به‌جز خانه دکمهٔ «بازگشت» را در هدر می‌گذارد (`ensureHeaderBack`/`parentPath` در `shell.js`). اگر صفحهٔ قبلی از همین سایت باشد `history.back()` اجرا می‌شود؛ در غیر این صورت (کاربرِ آمده از لینک ربات) یک سطح بالاتر در مسیر می‌رود: جلسه ← درس ← آزمون‌ها ← خانه، و صفحهٔ پرداخت آزمون ← صفحهٔ همان درس. صفحهٔ خاص می‌تواند با `data-shell-back="off"` آن را خاموش کند، به شرط اینکه راه بازگشت دیگری داشته باشد. در ربات‌ها هر صفحه باید دکمهٔ «بازگشت» به سطح قبل و «منوی اصلی» داشته باشد.
- صفحهٔ اصلی `/exams/` (طراحی ۲۰۲۶ با تایید مالک، `exams-hub-2026.css` و `hubHtml` در `exams-home.js`) مرحلهٔ انتخاب مسیر ندارد و مستقیم دو تب «بر اساس ترم» (پیش‌فرض؛ ترمِ تازه‌ترین مجموعهٔ نمونه‌سؤال) و «آرشیو رفرنس‌ها» را نشان می‌دهد: تب آرشیو رفرنس یک قفسهٔ جلد کتاب با فیلتر تخصص است (قیمت/دسترسی و تعداد آزمون و سؤال واقعی؛ رفرنس‌های بدون آزمون فقط در فهرست «به‌زودی»)، و تب ترم انتخاب‌گر ترم، آمار ترم و واحدها را به‌صورت ردیف‌های تخت در گروه‌های نظری/عملی/پری‌کلینیک/کارگاهی نشان می‌دهد. state همچنان در URL (`mode`، `term`، `unit`، `specialty`، `ref`) می‌ماند و نماهای عمیق‌تر مجموعه‌های واحد/رفرنس و صفحهٔ هر درس row-based باقی می‌مانند و نباید بدون درخواست صریح به grid چندستونه یا کارت‌های پراکنده تبدیل شوند.
- هر آزمون یا درس جدیدی که بعداً به بخش `exams` اضافه می‌شود باید از همان shell/shared template/API موجود استفاده کند؛ سوال‌ها نباید داخل HTML عمومی embed شوند، gate دسترسی/پرداخت باید shared و data-driven بماند، و title/meta/label/layout آن باید با الگوی آزمون‌های قبلی هم‌خوان بماند مگر استثناء صریح گفته شود.
- هر ماژول یا دیتاست جدید آزمون باید فقط از مسیر registry مشترک `public_html/api/exams_modules.php` به سیستم وصل شود؛ hardcode کردن require/hook درس‌محور در چند فایل مثل `exams_bank.php` و `exams_api.php` مجاز نیست.
- آزمون‌های جلسه‌به‌جلسهٔ مجموعه‌های نمونه‌سؤال (به‌جز ENT و پریو که نقشهٔ خودشان را دارند) فقط از نقشهٔ `public_html/api/exams_by_session_data.php` ساخته می‌شوند و سؤال‌ها را از آزمون‌های اصلی همان درس می‌خوانند؛ سؤال کپی نمی‌شود. هر سؤال فقط وقتی در یک جلسه می‌آید که پاسخنامه‌اش جلسه یا مبحث را مشخص کند. سؤال بدون گزینه با سؤال نمره‌دار در یک آزمون نمی‌آید (`review`). پس از هر تغییر نقشه `php scripts/build_exam_session_pages.php` اجرا شود؛ تست: `scripts/test_exams_by_session.php`.
- داده آزمون‌های reference ترم ۶ (`زرب`، `Burket`، `Peterson` و ...) per-course در `public_html/api/exams_term6_reference_data/<slug>.php` نگه‌داری می‌شود (هر فایل یک تابع `dent_exams_term6_reference_course_data_<slug>()`). ساخت/ویرایش این داده‌ها فقط با `scripts/build_term6_reference_courses.py` انجام شود؛ ساختن دوباره یک فایل تک و حجیم (مثل `exams_term6_reference_data.php` قدیمی، ~۴۱ مگابایت) که کل course map را یک‌جا require کند ممنوع است، چون دقیقاً همان عاملی بود که باعث 500/memory-limit در exam لایو شد. بارگذاری همیشه باید per-course و lazy از طریق `dent_exams_term6_reference_course_data_lazy()` در `exams_term6_reference_overrides.php` بماند.
- در تمام صفحه‌های `exams`، مخصوصاً صفحه‌های جلسه و پرداخت، هدر بالا و نوار پایین باید از shell سراسری سایت بیاید و با بقیه routeها یکسان بماند؛ داخل HTML یا JS آزمون نباید `site-header` موازی بسازد و session pageها نباید با `data-shell="off"` shell را خاموش کنند مگر با تایید صریح.
- در صفحه جلسه آزمون، محتوا نباید برای جا شدن در viewport به‌صورت اجباری `scale` یا کوچک شود؛ عرض stage باید هم‌عرض صفحه/شِل بماند و در صورت نیاز اسکرول کنترل‌شده از ریز و ناخوانا شدن محتوا بهتر است.
- صفحه جلسه آزمون باید page-surface باشد نه یک outer card بزرگ؛ کارت‌بودن اگر لازم است فقط در سکشن‌ها و بلوک‌های داخلی بیاید، نه به‌صورت یک پنل سراسری دور کل session stage.
- روی موبایل در `exams`، nested scroll تمام‌قد فقط وقتی مجاز است که واقعاً لازم و از نظر دسترسی آخرین آیتم‌ها زیر bottom-nav کامل تست شده باشد؛ در غیر این صورت page scroll عادی ترجیح دارد.

## 10.1) قرارداد واقعیت Production و کانسدریشن سراسری هر تغییر
- هیچ قابلیت، باگ‌فیکس، ریفکتور یا patch ظاهری فقط با دید UI یا فقط با جواب گرفتن از یک endpoint تمام‌شده محسوب نمی‌شود؛ هر تغییر باید در همه لایه‌های مرتبطِ واقعی production بررسی شود.
- این لایه‌ها `relevance-based` هستند، نه بهانه‌ای برای بازنویسی بی‌ربط؛ اگر change واقعاً یک لایه را درگیر نمی‌کند، باید همان‌جا صریح تشخیص داده شود و به refactor یا guard مصنوعیِ بی‌فایده تبدیل نشود.
- قبل از شروع هر تغییر، باید حداقل این‌ها برای خودت روشن باشد: منبع حقیقت داده، actorها و roleها، routeها و APIهای درگیر، stateهای `loading/empty/error/success`، failure mode محتمل، و اثر change روی deploy/cache/versioning.
- اگر یک تغییر فایل shared، shell، auth، storage، API مشترک، utility مشترک، design token یا route مشترک را لمس می‌کند، باید مثل تغییر production با ریسک رگرسیون بالا با آن رفتار شود؛ نه مثل patch موقت و موضعی.
- `Frontend / UX`: هر قابلیت جدید باید روی mobile و desktop، light و dark، RTL، safe-area، bottom-nav، keyboard/focus، `prefers-reduced-motion` و `performance-mode=lite` در صورت relevance بررسی شود و stateهای خالی، loading، error و success واضح و کاربرفهم داشته باشد.
- `APIs & Backend Logic`: هر endpoint یا action جدید باید validation و normalization ورودی، auth و permission backend، shape پاسخ پایدار، error message قابل‌استفاده و رفتار مشخص در timeout/failure داشته باشد؛ reliance صرف به کنترل UI مجاز نیست.
- `Database & Storage`: قبل از افزودن هر state جدید، source of truth آن باید روشن باشد؛ state پایدار نباید داخل HTML ثابت، cache موقت، فایل deploy-replaced یا متغیر runtime بی‌دوام نگه‌داری شود و write path باید تا حد ممکن در برابر overwrite/race/partial-write محافظه‌کار باشد.
- `Auth & Permissions`: هیچ دسترسی‌ای فقط با مخفی‌کردن دکمه یا شرط frontend امن فرض نمی‌شود؛ owner، representative، student، guest و cohort boundary باید در backend enforce شوند و دسترسی بین ورودی‌ها/کاربرها به‌صورت پیش‌فرض deny باشد مگر اجازه‌ی صریح.
- `Hosting & Deployment`: هر تغییری که route، asset، storage contract، upload flow یا dependency عملیاتی را تغییر می‌دهد باید از نظر deploy continuity، backup/mirror، live health-check و ریسک reset شدن state بررسی شود؛ fixی که فقط local سالم است کامل محسوب نمی‌شود.
- `Cloud / External Services`: هر اتصال به سرویس بیرونی یا upstream باید با فرض قطع‌شدن، timeout، تغییر markup/response و محدودیت شبکه طراحی شود؛ fallback، retry محدود، حفظ آخرین state معتبر و پیام خطای غیرکاذب از موفقیت‌نمایی مهم‌تر است.
- `CI/CD & Version Control`: هر تغییری که قرارداد رفتاری، workflow، اصول طراحی یا dependency اجرایی را عوض می‌کند باید در فایل‌های instruction/doc/script مرتبط هم منعکس شود؛ رفتار جدید بدون آپدیت مستندات پروژه کامل نیست.
- `Security & Isolation`: escape/sanitize متن و ورودی کاربر، عدم نشت secret به Git، sandbox بودن HTML/file public، least-privilege بودن لینک‌های عمومی و ندادن جزئیات حساس خطا به کاربر نهایی باید در تمام فیچرها رعایت شود.
- `Rate Limiting / Abuse`: login، sync، upload، broadcast، create/delete، submit و هر action قابل‌سوءاستفاده باید حداقل از نظر throttle، debounce، lock، nonce، duplicate-submit guard یا محدودیت scope بررسی شود؛ نبود rate limiter سراسری بهانه‌ی رها کردن abuse guard نیست.
- `Caching / CDN`: هر cache جدید باید strategy و invalidation مشخص داشته باشد؛ اگر route یا asset به stale cache حساس است، versioning یا busting آن باید جزئی از change باشد و hard-refresh راه‌حل رسمی مشکل محسوب نمی‌شود.
- `Load / Performance / Scaling`: در shared routeها نباید query، rerender، layout thrash، payload سنگین یا loop پرهزینه بی‌دلیل اضافه شود؛ پیاده‌سازی باید با رشد داده و cohortهای بیشتر هم degrade معقول داشته باشد، نه فقط روی dataset کوچک فعلی.
- `Error Tracking & Logs`: failureهای مهم باید لاگ/trace کافی برای عیب‌یابی واقعی بگذارند، اما بدون نشت secret یا داده حساس؛ `catch` خاموش یا پیام generic فقط وقتی مجاز است که fallback واقعی و قابل‌اعتماد وجود داشته باشد.
- `Availability & Recovery`: اگر sync/import/upload/upstream در میانه راه fail شد، سیستم باید تا حد ممکن آخرین state سالم را نگه دارد، destructive reset نکند و مسیر recovery روشن داشته باشد؛ پاک‌کردن data سالم برای شروع دوباره، راه‌حل پیش‌فرض نیست.
- `Validation Design`: هر validation یا guard جدیدی که برای enforce این اصول اضافه می‌شود باید تا حد ممکن deterministic، local-first، کم‌نویز، کم‌هزینه و low-false-positive باشد؛ check شکننده، مبهم، خیلی کند یا وابسته به شرایط ناپایدار production نباید بی‌محابا blocker پیش‌فرض deploy شود.
- `Definition of Done`: قبل از اعلام `completed` باید لایه‌های relevant از این بخش یا واقعاً verify شده باشند، یا صریحاً در گزارش نهایی گفته شود چرا برای آن change قابل‌اعمال نبوده‌اند.

## 10.2) چک‌لیست اجباری قبل از بستن هر قابلیت یا تغییر
- باید روشن باشد source of truth این تغییر کجاست و آیا deploy یا migration می‌تواند آن را reset، fork یا desync کند یا نه.
- باید سناریوی `loading / empty / error / success` و false-success آن flow بررسی شده باشد و toast یا banner موفقیت با end-state واقعی هماهنگ باشد.
- باید مشخص باشد چه roleها و چه cohortهایی مجاز به read/write این قابلیت هستند و همین منطق در backend تست یا حداقل بررسی صریح شده باشد.
- باید روی mobile و desktop، و هرجا relevant است روی light/dark، RTL، safe-area و overlap با bottom-nav retest انجام شود.
- باید اگر route shared یا API shared لمس شده، حداقل regression اصلی بخش‌های متاثر هم retest شود و فقط به «احتمالاً نمی‌شکند» اکتفا نشود.
- باید اگر asset، cache، service worker یا HTML route cache-sensitive تغییر کرده، versioning/invalidation مناسب هم انجام شده باشد.
- باید اگر change به upload، sync، import، external service، storage write یا عملیات زمان‌بر مربوط است، timeout، retry، cleanup و recovery path آن هم بررسی شده باشد.
- باید اگر change شامل متن UI، اصول طراحی یا workflow اجرایی است، فایل‌های `md` و instruction مرتبط هم همگام به‌روزرسانی شوند.
- validation سراسری قبل از deploy باید علاوه بر smoke و text-integrity، یک audit قراردادیِ دستورالعمل‌ها هم داشته باشد تا مواردی مثل zoom-lock، shell-off اشتباه، asset versioning، bypass شدن registry آزمون و خاموش‌شدن guardهای upload/shared nav زودتر fail شوند.
- هر audit یا check جدیدی که به deploy اضافه می‌شود باید اول از نظر نویز، سرعت، deterministic بودن، نیاز نداشتن به مداخله دستی، و عدم حساسیت به upstream/DNS/captcha/تغییرات volatile سنجیده شود؛ اگر این شرط‌ها را ندارد، باید advisory/post-deploy بماند نه blocker پیش‌فرض.
- checkهای blocker deploy باید ترجیحاً یا local باشند یا روی contractهای shared و پایدار تکیه کنند؛ dependency به سرویس بیرونی، داده زنده، یا UI volatile فقط وقتی blocker شود که خود change دقیقاً همان integration را دست زده باشد و failure آن واقعاً نشانه خرابی release باشد.

## 11) Workflow اجباری اجرای کار
1. وضعیت مخزن را بررسی کنید (`git status` + فایل‌های مرتبط).
2. مسئله را روی desktop/mobile بازتولید کنید.
3. رفتار واقعی شبکه، state و لایه‌های درگیرِ change مثل API، storage، auth، cache، deploy و dependencyهای بیرونی را بررسی کنید.
4. اصلاح scoped اعمال کنید؛ بدون بازنویسی بی‌مورد لایه‌هایی که به change ربط ندارند و بدون ساختن guard/checkی که بیش از خود change ریسک و پیچیدگی بیاورد.
5. retest کامل همان flow + سناریوهای وابسته + regression بخش‌های متاثر روی desktop/mobile و هر لایه‌ی relevant از بخش `10.1` و `10.2`.
6. وضعیت را دقیق گزارش کنید: `completed` / `partial` / `blocked`، و اگر بخشی از لایه‌های relevant verify نشده‌اند یا عمداً scope نشده‌اند، صریحاً ذکر کنید.
7. برای integrated release، پس از merge به `main` و قبل از پاسخ نهایی release، فرمان زیر با SHA دقیق `origin/main` اجرا شود:
```powershell
pwsh -File scripts/complete_task.ps1 -ReleaseSha <exact-sha> -ServerConfig local
```
7.1. Feature branch خودش production deploy نمی‌کند؛ ادغام PR سبز در `main` و release همان SHA روی خود VPS (بدون لپ‌تاپ) مجاز است؛ DoD آن در `docs/DEVELOPMENT_WORKFLOW.md` است.
7.2. تغییر صرفاً workflow/docs/tests که production code/runtime را تغییر نداده است با CI و coherence check بسته می‌شود، نه empty deploy.
8. وضعیت integrated release فقط وقتی کامل است که backup، deploy exact-SHA، live health/log/smoke و rollback readiness موفق باشند.

## 12) Deploy پیش‌فرض
- اتمام source task و production deploy دو مرحله جدا هستند. فقط integrated release از SHA دقیق merge‌شده‌ی `origin/main` وارد release gate می‌شود؛ feature branch و تغییر صرفاً docs/tests/workflow production deploy نمی‌کنند.
- dry-run canonical:
```powershell
pwsh -File scripts/run_release_gate.ps1 -ReleaseSha <exact-origin-main-sha> -ServerConfig local -DryRun
```
- deploy canonical:
```powershell
pwsh -File scripts/run_release_gate.ps1 -ReleaseSha <exact-origin-main-sha> -ServerConfig local -Deploy
```
- alias بستن integrated release:
```powershell
pwsh -File scripts/complete_task.ps1 -ReleaseSha <exact-origin-main-sha> -ServerConfig local
```
- `complete_task.ps1` فقط همان `run_release_gate.ps1 -Deploy` را فراخوانی می‌کند و مسیر deploy مستقلی نیست. `run_release_gate.ps1` نیز فقط `scripts/deploy_site_vps.ps1` را برای website production اجرا می‌کند.
- deployerهای قدیمی cPanel/FTP از working tree حذف شده‌اند؛ تاریخچه Git فقط مرجع forensic است و هیچ wrapper یا recovery workflow نباید آن‌ها را اجرا یا دوباره به‌عنوان مسیر عملیاتی برگرداند.
- target production سایت فقط VPS ایران با layout `/srv/dentistry1402/current -> releases/<sha>` است. release workspace باید repository درست، `HEAD == ReleaseSha`، `origin/main == ReleaseSha` و worktree پاک داشته باشد.
- deploy website فقط code-only `public_html` را به release immutable می‌برد. `/srv/dentistry1402/shared/storage` و `/srv/dentistry1402/shared/server-only` باید در تمام مسیر محافظت شوند و از Git/laptop overwrite یا synchronize نشوند.
- قبل از activation، backup/rollback ورودیِ قابل‌تأیید و validation لازم است؛ بعد از activation نیز website/Telegram/Bale/storage health، lifecycle notification و `release-report.json` باید موفق باشند. failure بعد از activation باید rollback خودکار مسیر کد را فعال کند.
- اگر همان exact SHA از قبل active است، release فقط verification-only است و production mutation انجام نمی‌دهد.
- چک‌های deterministic و آفلاین repository از `scripts/run_static_checks.sh` اجرا می‌شوند و CI باید قبل از merge سبز باشد. جزئیات اجرایی release در `DEPLOY.md` و policy توسعه در `docs/DEVELOPMENT_WORKFLOW.md` مرجع هستند و این سه سند نباید درباره مسیر canonical با هم تناقض داشته باشند.

## 13) درصورت نیاز به تست سایت
credential انسانی مالک نباید در فایل‌های tracked، fixtureها، log یا command line ثبت شود.
برای تست مجاز، credential فقط از secret storage محلیِ ignored یا environment موقت خوانده شود.

## 14) تمیزی و پاکسازی
در صورت ایجاد فایل های موقت، تست، چت های موقت، آیتم های موقت و هرچیزی که برای تست انجام شده، حتما بعد اتمام کار پاکسازی انجام بده و حذفشون کن.

## 15) تغییر فایل در یکی از چت های دیگر!
اگر یک فایلی که تو تغییرش ندادی یهو تغییر کرد، احتمالا همزمان 2 یا 3 چت کدکس روشن بوده.
 اگر کمتر از 3 دقیقه در حال تغییر بود و مدام ادیت میشد، صبر کن و وقتی دیگر تغییر نکرد، تغییرات خودت رو توش اعمال کن. 
 اگر بیشتر از 3 دقیقه درحال تغییر بود، اون فایل رو اسکیپ کن و رو بقیه بخش های سایت کارات رو انجام بده، در انتهای کار دوباره اون فایل رو چک کن.

 ## 16) آپشن های مورد نیاز
 حین انجام کار هر آپشنی/کتابخانه‌ای/برنامه‌ای که برای انجام کار نیاز داری، مثل ffmpeg یا هرچیزی، خودت دانلود و رو سیستمم نصب کن تا برای دفعات بعد هم بماند. البته مواردی که کم کاربردی هستند و ممکن است حاوی ویروس باشند را نه!
 طبیعتا چیزهایی مثل پایتون، کتابخانه ها، اپلیکیشن و پیش نیاز های رایج و... مورد تایید هستند و مشکلی ندارند.

## 17) نحوه اتصال به اینترنت
برای تمامی سایت های ایرانی بدون پروکسی(در VS Code پروکسی قرار داده شده)
برای تمامی سایت های عادی و خارجی و غیر ایرانی پروکسی با ادرس 127.0.0.1 و پورت 10808

## 18) دسترسی سرویس‌های خارجی پروژه
- برای سرویس‌های ایرانی مرتبط با همین پروژه، از جمله پنل میهن‌وب‌هاست، هاست دانلود `dl.dentistry1402tums.ir`، host فنی `cpdl1.mihanbank.com` و لینک‌های ایرانی منابع، بدون پروکسی عمل کن.
- برای عملیات مربوط به هاست دانلود، ابتدا فایل محلی `.codex-local/mihan-download-host.json` را بخوان و از همان credentials استفاده کن.
- لینک مستقیم cPanel/ورود این سرویس هم باید در همان فایل محلی secret نگه‌داری شود؛ از session URL موقت فقط به‌عنوان helper محلی استفاده کن و آن را به‌عنوان مقدار پایدار داخل Git کپی نکن.
- اگر لازم شد لینک‌های منابع روی سایت live به‌روزرسانی شوند، این کار باید از API/پنل مجاز همان قابلیت یا workflow تاییدشده انجام شود؛ نه با overwrite کورِ storage محلی.

## 19) قرارداد اعلان وضعیت دیپلوی
- مالک transport، صف پایدار، retry و secretهای Telegram/Bale/Website پروژه‌ی `IntegratedDent1402Tums` و قرارداد `docs/DEPLOY_STATUS_NOTIFIER.md` همان پروژه است.
- این مخزن فقط lifecycle دیپلوی سایت را با `service=website` emit می‌کند: ابتدا `started` و سپس دقیقاً یکی از `succeeded`، `failed` یا `rolled_back`.
- event ID باید در retry ثابت بماند و queue شدن idempotent باشد. failure ارسال پیام نباید upload موفق سایت را دوباره اجرا کند.
- token و chat ID ربات Telegram/Bale و secret امضای سایت نباید در این مخزن، deploy arguments، Git، log یا manifest ذخیره شوند؛ ارسال مستقیم ad-hoc از اسکریپت‌های سایت ممنوع است.
- notifier همان دو lifecycle event را owner-only داخل سایت نیز ثبت می‌کند و آن‌ها را با `disablePush` از بازپخش workerهای Telegram/Bale خارج می‌کند؛ deploy عادی نباید اعلان legacy سومی بسازد.
- notifier سه‌کاناله روی VPS ایران نصب است؛ ادعای موفقیت هر deploy به queue شدن lifecycle و موفقیت کانال سایت در پاسخ همان event وابسته است.
