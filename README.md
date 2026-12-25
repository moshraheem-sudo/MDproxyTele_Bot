# MD Proxy Telegram Bot Publisher (`@MDproxyTele`)

منظومة آلية بالكامل تعمل عبر **GitHub Actions** (بدون خادم) لسحب بروكسيات MTProto من مستودع [`moshraheem-sudo/mtproto-auto-proxies`](https://github.com/moshraheem-sudo/mtproto-auto-proxies)، وفحصها بآلية **فحص MTProto ذكية حقيقية** (Handshake)، ثم نشر البروكسيات **النشطة فقط** في قناة [`@MDproxyTele`](https://t.me/MDproxyTele) كل **10 دقائق** بالتنسيق المطابق تماماً للقالب المعتمد مع زر `Connect`.

## المميزات الأساسية
- **جلب تلقائي من GitHub Raw:** يسحب من `best.txt`، `verified.txt`، `stable.txt`، `proxies.txt` (مع دعم رابط مخصص عبر Secret اختياري `PROXY_SOURCE_URL`).
- **فحص ذكي حقيقي (MTProto Handshake):** يبني ترويسة 64 بايت مشفرة بـ `AES-CTR` و`SHA-256` ويجري 3 محاولات متزامنة لكل بروكسي.
- **نشر النشط فقط:** يرفض البروكسيات الميتة وغير المستقرة، ويرتب النشطة حسب أعلى نسبة نجاح وأقل زمن استجابة (`latency_ms`).
- **إعادة النشر عند البقاء نشطاً:** ينشر البروكسيات النشطة حتى لو تكررت من دورة سابقة طالما ما زالت فعالة.
- **تشغيل كل 10 دقائق:** مجدول عبر `cron: "*/10 * * * *"` مع زر تشغيل يدوي `workflow_dispatch`.
- **حماية المفاتيح:** يتم حفظ `TELEGRAM_BOT_TOKEN` و`TELEGRAM_CHAT_ID` داخل **GitHub Actions Secrets** فقط ولا تُكتب داخل الكود.

## قالب النشر في القناة
```text
MD Proxy
Proxy MTProto
Server: 46.225.162.191
Port: 8443
Secret: dd10462821249bd7ac519130220c25d09
@MDproxyTele
قناة نبض العراق والعالم الإخباري 📢
@WorldNewsIRQ
```
مع زر تفاعلي: `Connect` يفتح رابط البروكسي مباشرة داخل تيليجرام.

## الأسرار المطلوبة في GitHub Secrets
| الاسم | الوصف |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | توكن البوت `@MDAILab_bot` |
| `TELEGRAM_CHAT_ID` | معرّف القناة `@MDproxyTele` |
| `PROXY_SOURCE_URL` | (اختياري) رابط خام مخصص لمصدر بروكسيات إضافي |

## التشغيل المحلي والاختبارات
```bash
pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m bot.publisher --dry-run --max-posts 3
```
