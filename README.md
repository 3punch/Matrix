# Matrix — AI University

یک شبیه‌سازی دانشگاهیِ عامل‌محور در ترمینال و مرورگر؛ مسیر B با Python و Rich. آریا و سارا می‌توانند گفتگو کنند، حافظهٔ خودشان را در SQLite نگه دارند و بعداً به همان گفتگو اشاره می‌کنند؛ دکتر کریمی هم در فهرست ایجنت‌هاست. **فاز ۵** بازتاب خودکار، رویدادهای تصادفی قابل کنترل و خروجی تحلیلی JSON را اضافه کرد. **فاز ۶** روابط و اعتماد بین ایجنت‌ها، پول و خرید ساده در دانشگاه را اضافه می‌کند. **فاز ۷** جدول کلاس‌ها، تکلیف و امتحان، پیشرفت هر ایجنت و تصمیم‌های مبتنی بر هدف تحصیلی را اضافه می‌کند. **فاز نهایی** همهٔ قابلیت‌ها را در یک نمایش قطعی سه‌روزه گرد هم می‌آورد و اجرای نصب‌شده را با سورس همسان می‌کند. Ollama همچنان اختیاری است؛ اگر سرویس، مدل یا JSON در دسترس نباشد، قوانین ادامه می‌دهند.

## اجرا

Python 3.11 یا جدیدتر لازم است:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt
python main.py
# نمایش یکپارچهٔ سه‌روزه، بدون نیاز به Ollama:
python main.py --showcase --width 80
```

در ترمینال تعاملی، هر ۲ ثانیه یک تیک جلو می‌رود (هر تیک = ۱۵ دقیقهٔ بازی). پیش‌فرض ۷ روز شبیه‌سازی است؛ با `Ctrl+C` زودتر خارج شوید. اگر خروجی به pipe یا فایل برود، به‌جای اجرای نامحدود، یک تصویر متنی از وضعیت اولیه چاپ می‌شود.

```bash
python main.py --no-live                         # تصویر اولیه
python main.py --no-live --ticks 4               # اولین تصمیم LLM یا fallback
python main.py --no-llm --no-live --ticks 14     # آریا و سارا؛ قوانین بدون شبکه
python main.py --agents 1 --no-llm --ticks 14    # رفتار تک‌ایجنتی روز ۲
python main.py --agents 3 --no-llm --ticks 1     # اضافه کردن دکتر کریمی
python main.py --ticks 18 --tick-seconds 0.2
python main.py --movement-per-tick 2
python main.py --unlimited
python main.py --days 1
python main.py --config config.yaml --width 80
```

`config.yaml` برای اجرای CLI پیش‌فرض دو ایجنت (آریا و سارا) و حافظهٔ فایل‌محور دارد. پس از نصب wheel نیز همان پیش‌فرض‌ها از فایل منابع پکیج بارگذاری می‌شوند؛ `--config PATH` تنظیمات دلخواه را جایگزین می‌کند. `SimulationConfig()` در API برای سازگاری تک‌ایجنتی و حافظهٔ موقت (`:memory:`) است؛ با `SimulationConfig(agent_count=2)` یا `--agents 2` چندایجنتی فعال می‌شود. در حالت `--no-live`، بدون `--ticks` یا `--days` فقط وضعیت اولیه چاپ می‌شود. عرض پیشنهادی: ۸۰ ستون یا بیشتر؛ برای سه ایجنت با نمایش روابط، تصویر کامل ۳۲ خط است. برای نصب به صورت پکیج، `python -m pip install -e .` هم در دسترس است؛ پس از آن `ai-university` و `ai-university-web` قابل اجرا هستند. `--version` نسخهٔ نصب‌شده را نشان می‌دهد.

## پیش‌نمایش در مرورگر

برای دیدن همان شبیه‌سازی در مرورگر، سرور سبک پیش‌نمایش را اجرا کنید:

```bash
python -m web_preview --host 0.0.0.0 --port 8000
```

سپس در مرورگر `http://localhost:8000` را باز کنید؛ در محیط Arena، پیش‌نمایش روی همان پورت به‌صورت خودکار نمایش داده می‌شود. رابط شامل نقشه، نیازهای ایجنت‌ها، رویدادها، گفت‌وگو، حافظه، بازتاب، روابط، فروشگاه، اهداف تحصیلی و آمار است. دکمه‌های شروع/توقف، یک تیک، ریست، «نمایش یادآوری» و «نمایش کامل» در دسترس‌اند. برای باز شدن مستقیم روی نتیجهٔ نمایش سه‌روزه، `python -m web_preview --showcase` را اجرا کنید؛ نمایش متوقف و آمادهٔ بررسی است. «ریست» تنظیمات اولیهٔ سرور را برمی‌گرداند. می‌توانید سخنگو، مخاطب و لحن گفتگو را انتخاب کنید؛ در بخش اقتصاد هم خریدار، کالا و تعداد را تعیین کنید. در پنل «اهداف و پیشرفت تحصیلی» می‌توانید ایجنت و هدف را انتخاب کنید، کلاس، مطالعه، تحویل تکلیف، امتحان یا مشاوره را شروع کنید. در بخش تحلیل می‌توانید رویدادها را دستی اجرا یا خودکار را روشن/خاموش کنید و JSON را دانلود کنید؛ در بخش حافظه هم می‌توانید برای ایجنت انتخابی بازتاب دستی بسازید. پیش‌نمایش به‌صورت پیش‌فرض آفلاین و با حافظهٔ موقت اجرا می‌شود؛ برای سه ایجنت یا ذخیرهٔ حافظه:

```bash
python -m web_preview --agents 3 --memory-db data/browser.sqlite3
```

پس از نصب پکیج، دستور `ai-university-web` نیز در دسترس است. مسیرهای `GET /api/state` و `GET /api/analysis` برای وضعیت و گزارش JSON در دسترس‌اند. `POST /api/control` علاوه بر کنترل‌های قبلی، `{"action":"talk","speaker":"aria","listener":"sara","tone":"negative"}`، `{"action":"buy","agent":"aria","item":"coffee","quantity":1}`، `{"action":"set_goal","agent":"aria","goal":"math_exam"}` و `{"action":"showcase"}` را می‌پذیرد. برای غیرفعال کردن خودکار در مرورگر می‌توانید `--no-random-events` یا `--no-reflections` را بدهید؛ اجرای دستی رویداد همچنان مجاز است. برای روابط/خرید/اهداف تحصیلی هم `--no-social`، `--no-economy` و `--no-academics` موجودند؛ `--auto-buy` خرید خودکار غذا را فعال می‌کند و `--memory-session NAME` نشست پایدار را جدا می‌کند. حالت ترمینال و اتصال اختیاری Ollama هم در دسترس‌اند.

## فاز نهایی: نمایش یکپارچه و آماده‌سازی انتشار

نمایش کامل، سه ایجنت را بدون Ollama و با حافظهٔ موقت به روز ۳ ساعت `16:00` می‌رساند. ترتیب ثابت است و هر بار همان نتیجه را می‌دهد؛ رویدادهای دستی، گفتگو و یادآوری، روابط، خرید، بازتاب، مطالعه، کلاس، تدریس، مشاوره، تکلیف و امتحان در یک اجرا دیده می‌شوند. آریا و سارا هر دو تکلیف و امتحان خود را بدون تأخیر با نمرهٔ `100/100` می‌گذرانند؛ دکتر کریمی هر دو درس را تدریس می‌کند و مشاوره هم ارائه می‌دهد.

```bash
python main.py --showcase --width 80
python main.py --showcase --analysis                 # فقط JSON معتبر در stdout
python main.py --showcase --analysis data/showcase.json
python -m web_preview --showcase --port 8000
python main.py --version
```

`--showcase` مستقل است؛ تنظیمات و زمان‌بندی آن ثابت‌اند و با `--ticks`، `--agents`، `--config`، `--llm`، `--no-memory` یا تنظیمات دستی قابلیت‌ها ترکیب نمی‌شود. `--analysis`، `--width` و `--no-live` قابل استفاده‌اند. نمایش قدیمی `--demo` برای دو گفت‌وگوی آریا و سارا همچنان در دسترس است. در مرورگر، دکمهٔ «نمایش کامل» نتیجه را در بالای داشبورد نشان می‌دهد؛ `GET /api/state` فیلد `showcase` دارد (`null` در حالت عادی) و `GET /api/analysis` پس از نمایش، همان خلاصه را به‌صورت اختیاری در فیلد `showcase` می‌دهد. گزارش اصلی و `schema_version: 1` برای اجرای عادی حفظ شده‌اند.

API نمونه:

```python
from sim.scheduler import Scheduler
from sim.showcase import run_showcase, showcase_config

scheduler = Scheduler(showcase_config())
try:
    print(run_showcase(scheduler))
finally:
    scheduler.close_memory()
```

## گفت‌وگو و نمایش یادآوری

نمایش قطعی و آفلاین، بدون نیاز به Ollama:

```bash
python main.py --demo --width 80
```

این نمایش دو گفت‌وگوی کوتاه بین آریا و سارا را اجرا می‌کند. در گفت‌وگوی دوم، سارا جملهٔ قبلی آریا را از حافظهٔ خودش برمی‌گرداند و آریا هم همان گفتگو را به یاد می‌آورد. برای اینکه هر بار نتیجه قطعی باشد، حالت `--demo` به‌صورت پیش‌فرض حافظهٔ موقت دارد و قوانین خودکار/LLM را برای این سناریو غیرفعال می‌کند؛ برای ذخیرهٔ نمایش روی دیسک:

```bash
python main.py --demo --memory-db data/demo.sqlite3
python main.py --memories sara --query "پروژه گروهی" --memory-db data/demo.sqlite3
```

نمونهٔ خروجی:

```text
D1 08:15 | پروژه گروهی
آریا → سارا: سارا، برای پروژهٔ گروهی با هم کار کنیم؟
سارا → آریا: بله، برای پروژه گروهی می‌توانیم با هم هماهنگ کنیم.
D1 09:00 | پروژه گروهی
سارا → آریا: یادم هست، آریا گفت: «سارا، برای پروژهٔ گروهی با هم کار کنیم؟»؛ دربارهٔ پروژه گروهی ادامه بدهیم؟
آریا → سارا: بله، من هم همان گفتگو دربارهٔ پروژه گروهی را به یاد دارم؛ ادامه بدهیم.
```

شروع دستی گفتگو در شبیه‌سازی عادی:

```bash
python main.py --talk aria sara --topic "پروژه گروهی" --message "برای پروژه با هم کار کنیم؟" --no-llm --ticks 3
python main.py --talk aria karimi --topic "مشاوره" --no-llm --ticks 4
```

نام‌ها، شناسه‌ها و نشانگرها پذیرفته می‌شوند: `aria`/`آریا`/`A`، `sara`/`سارا`/`S`، `karimi`/`دکتر کریمی`/`K`. اگر مخاطب دکتر کریمی باشد و `--agents` تعیین نشده باشد، CLI خودکار سه ایجنت فعال می‌کند. گفت‌وگو با خود، با ایجنت غیرفعال، با ایجنت خوابیده یا در کتابخانه مجاز نیست. فاصلهٔ پیش‌فرض گفتگو ۲ خانهٔ منهتن است؛ اگر دورتر باشند، سخنگو به سمت مخاطب حرکت می‌کند. هر گفتگو یک بار ثبت می‌شود و اجتماع هر دو نفر را بالا می‌برد.

## حافظهٔ پایدار و بازیابی

- فایل پیش‌فرض CLI: `data/memories.sqlite3`؛ مسیر قابل تغییر با `--memory-db` یا `memory.path` در YAML است. `:memory:` فقط برای همان فرایند است و `--no-memory` ذخیره/بازیابی را غیرفعال می‌کند.
- حافظه‌ها برای هر ایجنت جداگانه‌اند. نوع‌ها: `observation` (از جمله گفتگو، تکمیل اقدام و رویداد دانشگاه)، `plan` (برنامهٔ روز و تصمیم‌ها) و `reflection` (نتیجه‌گیری خودکار یا دستی از مشاهده‌ها).
- هر رکورد شامل شناسه، ایجنت، نوع، متن، تیک/روز/ساعت بازی، اهمیت ۰ تا ۱۰، برچسب، زمان ایجاد و نشست است. دو طرف گفتگو رکوردهای جداگانه با همان متن دریافت می‌کنند.
- بازیابی با وزن‌های پیش‌فرض `recency=0.3`، `importance=0.3` و `similarity=0.4` انجام می‌شود. تازگی با نیمه‌عمر ۲۴ تیک کاهش می‌یابد؛ شباهت فارسی/انگلیسی به‌صورت واژگانی است و در صورت وجود embedding، شباهت کسینوسی هم در نظر گرفته می‌شود. embedding اختیاری است و برای کارکرد پایه به سرویس خارجی نیاز نیست.
- نشست پیش‌فرض `default` حافظه‌های همان ایجنت را بین اجراها می‌بیند. با `--memory-session NAME` می‌توان نشست جدیدی جدا کرد؛ `--memories` و بازیابی فقط همان نشست را می‌بینند.
- در هر تصمیم LLM، خاطره‌های مرتبط به پرامپت اضافه می‌شوند. در حالت بدون LLM، گفت‌وگو همچنان از حافظه استفاده می‌کند و قوانین جایگزین فعال‌اند.

```bash
python main.py --memories aria --memory-db data/memories.sqlite3
python main.py --memories sara --query "پروژه گروهی" --memory-db data/memories.sqlite3
```

API نمونه:

```python
from sim.config import SimulationConfig
from sim.scheduler import Scheduler

scheduler = Scheduler(SimulationConfig(agent_count=2, memory_path="data/example.sqlite3"))
scheduler.talk_to("aria", "sara", topic="پروژه گروهی", message="برای پروژه با هم کار کنیم؟")
scheduler.advance()
for record in scheduler.retrieve_memories("sara", "پروژه گروهی"):
    print(record.content)
scheduler.close_memory()
```

## فاز ۵: بازتاب، رویداد و تحلیل

### بازتاب خودکار

بازتاب‌ها بدون Ollama و با قواعد قطعی فارسی ساخته می‌شوند. هر ۱۲ تیک (۳ ساعت بازی با تنظیم پیش‌فرض)، هر ایجنت مشاهده‌های تازهٔ خود را بررسی می‌کند. پیش‌فرض حداقل ۲ مشاهده با اهمیت ≥ ۳ و پنجرهٔ ۸ مشاهده است؛ برنامه‌های روزانه و بازتاب‌های قبلی به عنوان شاهد به کار نمی‌روند. بازتاب در حافظهٔ همان ایجنت با برچسب‌های `source:<id>` ذخیره می‌شود، شناسه‌های شاهد در متن هم درج می‌شوند و شاهدها دوباره استفاده نمی‌شوند، حتی پس از بازگشایی SQLite در همان نشست. آخرین بازتاب در تصمیم بعدی LLM اولویت دارد؛ در حالت آفلاین هم در حافظه و لاگ نمایش داده می‌شود. با `--no-memory` بازتاب ذخیره یا تولید نمی‌شود.

```bash
python main.py --no-llm --no-live --ticks 24 --memory-db :memory: --analysis
python main.py --no-llm --no-live --ticks 0 --memory-db :memory: --event guest_lecture --reflect aria --analysis
python main.py --no-llm --no-live --ticks 12 --no-reflections
```

`--reflect AGENT` در پایان اجرا یک بازتاب دستی می‌سازد و اگر فقط یک مشاهدهٔ واجد شرایط وجود داشته باشد هم کار می‌کند. اگر مشاهدهٔ تازه‌ای نباشد، بازتاب تکراری ساخته نمی‌شود. `--reflection-interval N` فاصلهٔ بررسی خودکار را تغییر می‌دهد.

### رویدادهای دانشگاه

رویدادهای خودکار پیش‌فرض هر ۱۶ تیک (۴ ساعت بازی) با احتمال ۲۵٪ بررسی می‌شوند. `seed: 42` پیش‌فرض است و همان تنظیمات و ترتیب اقدامات، همان دنبالهٔ رویدادها را تولید می‌کنند؛ برای عدم قطعیت `seed: null` یا `--event-seed random` را بدهید. `probability: 0` یا `--no-random-events` خودکار را غیرفعال می‌کند؛ اجرای دستی با `--event` یا مرورگر همچنان ممکن است و RNG خودکار را مصرف نمی‌کند.

| شناسه | رویداد | محل اثر | تغییر نیاز |
| --- | --- | --- | --- |
| `power_outage` | قطع برق | کلاس‌ها و کتابخانه | تمرکز −۵، انرژی −۲ |
| `guest_lecture` | سخنرانی مهمان | کلاس‌ها | تمرکز +۸ |
| `club_fair` | نمایشگاه انجمن‌ها | حیاط | اجتماع +۸ |
| `cafeteria_special` | منوی ویژهٔ کافه‌تریا | کافه‌تریا | گرسنگی −۸، انرژی +۳ |
| `rain` | باران | حیاط | انرژی −۳ |
| `exam_announcement` | اعلام امتحان | کلاس‌ها | تمرکز +۳ |

اعلان برای همهٔ ایجنت‌ها در حافظه و لاگ ثبت می‌شود؛ تغییر نیاز فقط برای ایجنت‌های حاضر در مکان‌های فهرست‌شده اعمال می‌شود و همیشه بین ۰ تا ۱۰۰ می‌ماند. رویداد اقدام در حال اجرا را قطع نمی‌کند.

```bash
python main.py --no-llm --no-live --ticks 32 --memory-db :memory: --event-interval 8 --event-probability 1 --event-seed 7 --analysis
python main.py --no-llm --no-live --ticks 0 --memory-db :memory: --event guest_lecture --event rain --analysis
```

### خروجی تحلیل

`--analysis` بدون مسیر فقط JSON معتبر در stdout چاپ می‌کند؛ با مسیر، فایل UTF-8 نوشته می‌شود و رفتار عادی نمایش حفظ می‌شود. `--analysis-json` نام دیگر همین گزینه است. گزارش شامل زمان، شمارش اقدام‌ها، گفت‌وگو، مشاهدهٔ ذخیره‌شده، برنامه، بازتاب و رویدادها، آمار نیازها (شروع/پایان/کمینه/بیشینه/میانگین) و زمان حضور در مکان‌هاست. آمار مخصوص اجرای فعلی است؛ حافظهٔ SQLite ممکن است از اجراهای قبلی باقی بماند. میانگین نیازها وضعیت اولیه و پایان هر تیک را در نظر می‌گیرد؛ حضور در مکان‌ها پایان هر تیک را می‌شمارد. تاریخچهٔ رویدادها و بازتاب‌های این اجرا همراه با شناسه‌های شاهد در گزارش است.

```bash
python main.py --no-llm --no-live --ticks 48 --memory-db :memory: --analysis data/analysis.json
python main.py --no-llm --no-live --ticks 0 --memory-db :memory: --analysis -
```

API نمونه:

```python
from sim.config import SimulationConfig
from sim.scheduler import Scheduler

scheduler = Scheduler(SimulationConfig(agent_count=2, random_event_probability=1))
scheduler.trigger_event("guest_lecture")
reflection = scheduler.reflect("aria", force=True)
for _ in range(16):
    scheduler.advance()
print(scheduler.analysis()["totals"])
scheduler.close_memory()
```

## فاز ۶: روابط، اعتماد و اقتصاد دانشگاه

### روابط و اعتماد

- برای هر ایجنت فعال، دیدگاه جداگانه نسبت به دیگر ایجنت‌ها نگه داشته می‌شود. مقدارهای `affinity` (تمایل/نزدیکی) و `trust` (اعتماد) از ‎−۱۰۰ تا ‎۱۰۰ هستند؛ در ابتدا هر دو صفر و وضعیت `stranger`/«ناشناخته» است. بعد از اولین گفتگو وضعیت «آشنا» می‌شود.
- لحن `positive` (پیش‌فرض) در هر گفت‌وگوی مجاز `+4` تمایل و `+2` اعتماد می‌دهد؛ `negative` دو برابر کاهش می‌دهد (`−8`/`−4`) و `neutral` امتیاز نمی‌دهد. گفتگوهای تکراری هنوز شمارش می‌شوند ولی امتیاز فقط پس از `social.cooldown_ticks` تیک (پیش‌فرض ۴) تغییر می‌کند؛ اولین گفتگو در هر اجرای جدید می‌تواند امتیاز بدهد، حتی اگر نشست قبلی ذخیره شده باشد. هر دو طرف در یک گفتگو امتیاز مشابه می‌گیرند و دو رکورد جداگانه در حافظه دارند.
- وضعیت `friend`/«دوست» وقتی است که تمایل ≥ ‎۲۵ و اعتماد ≥ ‎۱۰ باشد؛ `strained`/«تنش» اگر تمایل ≤ ‎−۲۵ یا اعتماد ≤ ‎−۲۰ باشد. قوانین خودکار مخاطب با امتیاز بالاتر (`affinity + 2 × trust`) را ترجیح می‌دهند و در اعتماد ≤ ‎−۵۰ از گفتگو خودکار با او اجتناب می‌کنند. گفتگوهای دستی همچنان ممکن‌اند؛ گفت‌وگو با خود، در کتابخانه یا با ایجنت خوابیده همچنان مجاز نیست.
- روابط با `--no-social` یا `social.enabled: false` غیرفعال می‌شوند؛ گفت‌وگوی عادی، حافظه و نیاز اجتماعی همچنان کار می‌کنند. امتیازها و تعداد گفتگو در SQLite و نشست فعلی ذخیره می‌شوند؛ با `--no-memory` فقط برای همان اجرا در حافظهٔ RAM هستند.

```bash
python main.py --no-llm --no-live --ticks 2 --memory-db :memory: --talk aria sara --talk-tone positive --analysis
python main.py --no-llm --no-live --ticks 2 --memory-db :memory: --talk aria sara --talk-tone negative --analysis
python main.py --relationships aria --memory-db data/memories.sqlite3
```

### پول و خرید

پیش‌فرض هر ایجنت ۱۰۰ واحد پول دارد. خرید دستی یا تصمیم LLM برای `buy` فقط در فروشگاه مربوط به کالا انجام می‌شود؛ اگر ایجنت دور باشد، ابتدا به آنجا می‌رود. اگر پول کافی نباشد، خرید شروع نمی‌شود و موجودی تغییر نمی‌کند. خرید در حین گفتگو در صف می‌ماند تا گفتگو تمام شود. تعداد خرید بین ۱ تا ۱۰ است و برای خریدهای چندتایی هزینه و اثر در همان تراکنش اعمال می‌شوند. اثر نیازها بلافاصله در زمان خرید اعمال می‌شود؛ موجودی، تعداد خریدهای همان کالا را نشان می‌دهد و مصرف جداگانه‌ای ندارد. خرید موفق به‌صورت تراکنش و مشاهدهٔ حافظه با برچسب `purchase` ثبت می‌شود؛ خرید ناموفق پول کم نمی‌کند.

| شناسه | کالا | فروشگاه | قیمت پیش‌فرض | اثر هر واحد |
| --- | --- | --- | ---: | --- |
| `food` | غذا | `cafeteria` | ۱۵ | گرسنگی −۲۵ |
| `coffee` | قهوه | `cafeteria` | ۸ | انرژی +۱۰، تمرکز +۳ |
| `snack` | میان‌وعده | `cafeteria` | ۶ | گرسنگی −۱۰ |
| `book` | کتاب | `library` | ۲۵ | تمرکز +۱۵ |

خرید خودکار غذا پیش‌فرض خاموش است تا رفتارهای فازهای قبلی حفظ شوند. با `--auto-buy` یا `economy.auto_buy: true`، قوانین هنگام گرسنگی بالا اگر پول کافی باشد غذا می‌خرند؛ اگر پول کافی نباشد، رفتار قدیمی `eat` بدون هزینه ادامه می‌دهد. `--daily-allowance N` یا `economy.daily_allowance` کمک‌هزینهٔ روزانهٔ اختیاری است؛ پیش‌فرض صفر است. قیمت‌ها در `economy.prices` قابل تغییرند. با `--no-economy` یا `economy.enabled: false` خرید و پول غیرفعال می‌شوند. برای شروع مجدد با پول جدید، نشست تازه (`--memory-session NAME`) یا `--memory-db :memory:` بدهید؛ در غیر این صورت کیف پول همان نشست از SQLite بازیابی می‌شود.

```bash
python main.py --shop
python main.py --wallet aria --memory-db data/memories.sqlite3
python main.py --no-llm --no-live --ticks 15 --memory-db :memory: --buy coffee --quantity 2 --analysis
python main.py --no-llm --no-live --ticks 15 --memory-db :memory: --buy book --buyer sara --analysis
python main.py --no-llm --no-live --ticks 24 --memory-db :memory: --auto-buy --starting-money 50 --daily-allowance 5 --analysis
```

`--buy` بدون `--buyer` در اجرای عادی برای آریا است؛ اگر با `--talk` ترکیب شود، خریدار پیش‌فرض همان سخنگو است. برای خریدهای دور، تیک کافی بدهید یا `--movement-per-tick` را افزایش دهید. در مرورگر، انتخاب خریدار، کالا و تعداد و تاریخچهٔ خرید در پنل «اقتصاد دانشگاه» موجود است. در ترمینال، وضعیت پول و اعتماد در پنل ایجنت‌ها نمایش داده می‌شود؛ با `--relationships` و `--wallet` هم می‌توان وضعیت نشست را جداگانه دید.

گزارش `--analysis` و `/api/analysis` اکنون شامل `relationships`، `social_tones`، شمارش تعامل/تغییر رابطه، `economy.balances`، `economy.inventory`، `economy.items_purchased` و `economy.transactions` است. آمار خریدهای این اجرا از تاریخچهٔ پایدار نشست جداست؛ `/api/state` و `--wallet` تاریخچهٔ نشست را نشان می‌دهند.

API نمونه:

```python
from sim.config import SimulationConfig
from sim.scheduler import Scheduler

scheduler = Scheduler(SimulationConfig(agent_count=2, economy_auto_buy=True))
scheduler.talk_to("aria", "sara", tone="positive")
for _ in range(2):
    scheduler.advance()
print(scheduler.get_relationship("aria", "sara").trust)
scheduler.buy("aria", "coffee", quantity=2)
for _ in range(15):
    scheduler.advance()
print(scheduler.get_wallet("aria"))
print(scheduler.get_transactions("aria"))
scheduler.close_memory()
```

## فاز ۷: جدول کلاس، تکلیف، امتحان و اهداف تحصیلی

### جدول و پیشرفت

- درس‌های پیش‌فرض: `math` (ریاضی، آریا، `classroom_101`) هر روز ساعت `14:00` و `programming` (برنامه‌نویسی، سارا، `classroom_102`) هر روز ساعت `15:00`. هر کلاس پیش‌فرض ۶۰ دقیقه است؛ دکتر کریمی می‌تواند هر دو را تدریس کند. کلاس‌ها روزانه تکرار می‌شوند و حضور هر ایجنت برای هر درس و روز فقط یک بار ثبت می‌شود. اگر ایجنت از قبل در کلاس باشد، حضور با اقدام یک‌تیکی بلافاصله ثبت می‌شود؛ در غیر این صورت ابتدا به کلاس می‌رود.
- تکلیف ریاضی و برنامه‌نویسی پیش‌فرض روز ۲ به‌ترتیب ساعت `18:00` و `19:00` موعد دارند؛ هدف پیشرفت هر تکلیف `40`. امتحان‌ها روز ۳ به‌ترتیب ساعت `14:00` و `15:00` برگزار می‌شوند؛ هدف آمادگی `70`. زمان امتحان با ساعت کلاس همان درس هماهنگ است. تکلیف را می‌توان زودتر تحویل داد؛ امتحان فقط از زمان مقرر یا بعد از آن مجاز است. تکلیف/امتحان تأخیری با جریمهٔ پیش‌فرض ۲۰ نمره ثبت می‌شود.
- هر مطالعهٔ کامل در درس، پیشرفت درس را `10` افزایش می‌دهد (حداکثر ۱۰۰). مطالعهٔ مشخص برای تکلیف، پیشرفت تکلیف را `20` افزایش می‌دهد؛ مطالعهٔ عمومی همان درس پیشرفت تکلیفِ باز را `10` افزایش می‌دهد. حضور در کلاس یا تدریس، پیشرفت درس را `15` افزایش می‌دهد. نمرهٔ تکلیف از پیشرفت تکلیف و نمرهٔ امتحان از پیشرفت درس نسبت به هدف محاسبه می‌شود و بین ۰ تا ۱۰۰ محدود است.
- آریا پیش‌فرض هدف `math_assignment` و سارا `programming_assignment` دارند؛ دکتر کریمی هدف `teaching` دارد. هدف‌های قابل انتخاب: درس، تکلیف، امتحان و برای استاد `teaching` یا `office_hours`. انتخاب دستی هدف، مطالعهٔ هدفمند را در اولویت قرار می‌دهد؛ پس از تحویل تکلیف، هدف پیش‌فرض به امتحان همان درس تغییر می‌کند. نیازهای فوری (گرسنگی و انرژی) معمولاً اولویت دارند؛ برای کلاس نزدیک یا امتحانِ روز جاری، ایجنت حاضر در کلاس می‌تواند منتظر بماند و برای امتحان زودتر حرکت کند. قوانین آفلاین کلاس‌های نزدیک را در نظر می‌گیرند، برای تکلیف آماده نزدیک موعد تحویل می‌دهند و هنگام رسیدن زمان امتحان اقدام می‌کنند.
- پیشرفت، حضور، نمره‌ها، هدف و شمارش مطالعه/تدریس/مشاوره برای هر ایجنت در SQLite و نشست فعلی ذخیره می‌شوند. با `--no-memory` فقط در همان اجرا باقی می‌مانند؛ با `--no-academics` یا `academics.enabled: false` این قابلیت غیرفعال می‌شود و مطالعهٔ عمومی قدیمی همچنان کار می‌کند. تاریخچهٔ تحلیلی فقط برای اجرای فعلی است؛ پیشرفت ممکن است از همان نشست قبلی بازیابی شود.

### ترمینال و مرورگر

```bash
python main.py --timetable
python main.py --academic-progress aria --memory-db data/memories.sqlite3
python main.py --academic-progress all --agents 3 --memory-db :memory:
python main.py --no-llm --no-live --ticks 0 --memory-db :memory: --set-goal aria math_exam --analysis
python main.py --no-llm --no-live --ticks 0 --memory-db :memory: --class-time math=08:00 --attend aria math --analysis
python main.py --no-llm --no-live --ticks 8 --movement-per-tick 3 --memory-db :memory: --study aria math_assignment --analysis
python main.py --no-llm --no-live --ticks 0 --memory-db :memory: --office-hours --analysis
```

`--study`، `--attend-class`، `--submit-assignment` و `--take-exam` می‌توانند ایجنت و درس/تکلیف را بگیرند؛ اگر ایجنت حذف شود، آریا پیش‌فرض است. نام‌های کوتاه `--attend`، `--submit` و `--exam` هم در دسترس‌اند. `--class-time COURSE=HH:MM` قابل تکرار است؛ `--assignment-due-day` و `--exam-due-day` هم قابل تغییرند. برای تحویل تکلیف باید پیشرفت کافی باشد؛ برای امتحان باید زمان مقرر رسیده باشد. در مرورگر، انتخاب ایجنت، هدف، درس و تکلیف/امتحان در پنل تحصیلی انجام می‌شود و وضعیت، نمره و تاریخچهٔ فعالیت‌ها نمایش داده می‌شود.

`POST /api/control` برای اهداف تحصیلی این عملیات را می‌پذیرد: `set_goal`، `study`، `attend_class`، `submit_assignment`، `take_exam` و `office_hours`. مثال‌ها:

```json
{"action":"set_goal","agent":"aria","goal":"math_exam"}
{"action":"study","agent":"aria","course":"math","task":"math_assignment"}
{"action":"attend_class","agent":"aria","course":"math"}
{"action":"submit_assignment","agent":"aria","task":"math_assignment"}
{"action":"take_exam","agent":"aria","task":"math_exam"}
```

گزارش `--analysis` و `/api/analysis` شامل `academic.timetable`، `academic.tasks`، `academic.progress` و `academic.history` و شمارش مطالعه، کلاس، تکلیف، امتحان، تأخیر، تدریس، مشاوره و تغییر هدف است. `/api/state` همان جدول و پیشرفت را همراه با گزینه‌های هدف هر ایجنت برمی‌گرداند. در ترمینال، پنل ایجنت‌ها خلاصهٔ پیشرفت و هدف را نمایش می‌دهد.

API نمونه:

```python
from sim.config import SimulationConfig
from sim.scheduler import Scheduler

scheduler = Scheduler(SimulationConfig(agent_count=2))
scheduler.set_academic_goal("aria", "math_exam")
print(scheduler.academic_timetable("aria"))
print(scheduler.academic_task_list("aria"))
for _ in range(12):
    scheduler.advance()
print(scheduler.get_academic_progress("aria").to_dict())
scheduler.close_memory()
```

## اتصال Ollama

`config.yaml` به‌صورت پیش‌فرض `llm.enabled: true` دارد. اگر Ollama در دسترس نباشد، شبیه‌سازی متوقف نمی‌شود؛ وضعیت `Planner: fallback` نمایش داده می‌شود و قوانین ادامه می‌دهند. برای اجرای کاملاً آفلاین از `--no-llm` استفاده کن.

```bash
ollama serve                    # اگر سرویس از قبل اجرا نیست
ollama pull qwen2.5:3b
python main.py --check-llm
python main.py --llm --model qwen2.5:3b --ollama-url http://127.0.0.1:11434
```

`--check-llm` سرویس و وجود مدل را بررسی می‌کند و سپس خارج می‌شود. آدرس پیش‌فرض `http://127.0.0.1:11434` است. تصمیم‌گیری در تیک اول و سپس هر ۴ تیک انجام می‌شود؛ تکمیل یک اقدام یا گفتگو هم می‌تواند تصمیم تازه درخواست کند. درخواست‌ها غیرهمزمان‌اند و در حالت تعاملی ساعت شبیه‌سازی هنگام انتظار برای مدل متوقف نمی‌شود. در حالت `--no-live --ticks N`، برنامه برای تصمیم‌های موعددار منتظر می‌ماند تا نتیجه قابل مشاهده باشد.

خروجی مدل باید یک شیء JSON معتبر باشد. اقدام‌های مجاز: `move_to`, `eat`, `rest`, `sleep`, `study`, `talk_to`, `buy`, `attend_class`, `submit_assignment`, `take_exam`, `office_hours`, `idle`. برای `move_to` مقصد باید شناسهٔ مکان باشد؛ برای `talk_to` مقدار `agent` باید شناسهٔ ایجنت فعال باشد. `topic`، `message` و `tone` (`positive`/`neutral`/`negative`) اختیاری‌اند. برای `buy` مقدار `item` باید شناسهٔ فروشگاه باشد و `quantity` اختیاری بین ۱ تا ۱۰ است. برای `study` می‌توانید `course` یا `task` بدهید؛ `attend_class` فقط در ساعت کلاس، `submit_assignment` فقط با پیشرفت کافی و `take_exam` فقط از زمان مقرر مجاز است. پرامپت شامل پول، موجودی، روابط، قیمت‌ها، هدف تحصیلی، جدول کلاس و موعدهای تکلیف/امتحان است. `duration` بین ۱ تا ۴ است. JSON نامعتبر یک بار دوباره درخواست می‌شود؛ اگر باز هم نامعتبر بود یا سرویس در دسترس نبود، قوانین جایگزین می‌شوند.

```json
{"action":"talk_to","agent":"sara","topic":"پروژه گروهی","reason":"هماهنگی با هم‌تیمی"}
```

برای ذخیرهٔ تصمیم‌ها و خطاها به‌صورت JSONL:

```bash
python main.py --no-live --ticks 8 --plan-log data/plans.jsonl
```

لاگ شامل تیک، ایجنت، منبع تصمیم، اقدام، مدل و خطا است. فایل‌های `*.db` و `*.sqlite3` و خروجی‌های JSON/JSONL در `data/` در Git نادیده گرفته می‌شوند.

## نقشه و رفتار پایه

- چهار اتاق بالا: کلاس ۱۰۱ (ریاضی)، کلاس ۱۰۲ (برنامه‌نویسی)، کتابخانه، دفتر استاد.
- سه اتاق پایین: کافه‌تریا، حیاط، خوابگاه. راهروی دو ردیفی همه را به هم وصل می‌کند.
- آریا (`A`) در کلاس ۱۰۱ `(2, 2)` شروع می‌کند؛ سارا (`S`) در راهرو `(1, 4)`؛ دکتر کریمی (`K`) در کلاس ۱۰۱ `(3, 2)` و دفتر استاد خانهٔ اوست. حرکت افقی/عمودی است و از دیوار عبور نمی‌کند.
- هر تیک: گرسنگی `+5`، انرژی `-1`، تمرکز `-1` و اجتماع `-1`؛ همهٔ نیازها بین ۰ تا ۱۰۰ محدود می‌مانند. اثرات محل هم اعمال می‌شوند.
- قوانین جایگزین: گرسنگی ≥ ۶۵ → غذا؛ انرژی ≤ ۲۵ → خواب شبانه یا استراحت؛ کلاس‌های فعال/نزدیک و اهداف تحصیلی صریح یا موعددار؛ تمرکز ≤ ۴۵ → مطالعه؛ اجتماع ≤ ۳۰ → گفتگو با ایجنت مناسب، وگرنه استراحت در حیاط. خواب فقط بین ۲۳:۰۰ تا ۰۶:۰۰ مجاز است.
- آستانه‌ها، نرخ‌ها، فاصله و cooldown گفتگو، timeout، retry و تنظیمات مدل در `config.yaml` قابل تغییرند.

## ساختار

```text
main.py                 # CLI / Rich Live / بررسی Ollama / نمایش گفتگو و حافظه
config.yaml             # زمان، حرکت، رفتار، حافظه، بازتاب، رویداد، روابط، اقتصاد، اهداف تحصیلی و Ollama
world/map.py            # نقشهٔ ۲۰×۱۰، مکان‌ها و تایل‌ها
world/pathfind.py       # A* قطعی با مسیرهای افقی/عمودی
world/renderer.py       # نقشه، چند ایجنت، وضعیت اقدام، گفتگو و منبع تصمیم
agents/agent.py         # آریا، سارا، دکتر کریمی و وضعیت ایجنت
agents/actions.py        # move_to, eat, rest, sleep, study, talk_to, buy, academic actions, idle
agents/behavior.py      # قوانین جایگزین، انتخاب مخاطب و اولویت اهداف تحصیلی
agents/dialogue.py      # گفت‌وگوی کوتاه فارسی، لحن و یادآوری حافظه
agents/social.py        # روابط جهت‌دار، اعتماد و لحن گفتگو
agents/economy.py       # کاتالوگ فروشگاه و تراکنش‌ها
agents/academics.py     # درس‌ها، جدول، تکلیف، امتحان و پیشرفت هر ایجنت
agents/memory.py        # SQLite، خاطره‌ها، روابط، کیف پول، تراکنش‌ها و پیشرفت تحصیلی
agents/reflection.py    # بازتاب قطعی فارسی با ارجاع به مشاهده‌ها
agents/planner.py       # پرامپت، JSON parsing و schema validation
llm/ollama_client.py    # HTTP async، JSON mode، retry و health check
llm/prompts/            # system و plan prompt
sim/config.py           # خواندن و اعتبارسنجی تنظیمات
sim/default_config.yaml # پیش‌فرض‌های CLI داخل wheel
sim/scheduler.py        # ساعت، نیازها، حافظه، گفتگو، بازتاب، رویداد، روابط، خرید و اهداف تحصیلی
sim/showcase.py         # نمایش قطعی سه‌روزه و یکپارچه
sim/events.py           # رویدادهای لاگ و کاتالوگ رویدادهای دانشگاه
sim/analysis.py         # آمار اجرایی و گزارش JSON
web_preview/            # سرور پیش‌نمایش مرورگر و رابط RTL
data/                  # SQLite و لاگ اختیاری؛ فایل‌های محلی Git نمی‌شوند
```

## تست

```bash
python -m unittest discover -s tests -v
```

تست‌ها از پاسخ‌های شبیه‌سازی‌شدهٔ Ollama استفاده می‌کنند؛ برای اجرای آن‌ها نیازی به سرویس واقعی نیست. بازتاب‌ها و رویدادهای تصادفی هم به‌صورت آفلاین و با seed ثابت تست می‌شوند. روابط، خرید، جدول کلاس، تکلیف و امتحان، پیشرفت و هدف‌های تحصیلی، ماندگاری SQLite و کنترل‌های ترمینال و مرورگر هم پوشش تست دارند. تست‌های فاز نهایی، قطعی بودن نمایش، سازگاری تنظیمات پکیج و API، نسخهٔ فرمان‌ها و کنترل‌های HTTP را هم بررسی می‌کنند.
