# What is new

[العربية](#العربية)

## After 0.4.0

- One command installs what is missing and opens the page, on Windows, macOS and Linux. Tried on Windows only.
- The README shows the new parts in films and explains them step by step.

## 0.4.0 (30 December 2026)

![English: a word is crossed out and corrected, a wrong word is crossed out before another one, and the answer gets a frame drawn by hand](assets/correct.gif)

**Correct like on paper**

- Cross a word out and write the correction after it. Without a correction a wrong word is crossed out and yours follows it. Twelve kinds of strikes, each drawn anew.
- A frame drawn by hand around an answer.
- The `=` signs of several steps under each other.

**Paper**

- Your own paper from a picture or a PDF, with its margins and lines.
- Choose the number of pages, and the writing fits itself to it with the same letters.
- Titles, questions and equations in colors of their own, and a hand that gets tired, both only if you turn them on.
- Three PDF sizes.
- Lines no longer run into each other, and words keep a clear space between them.

**Letters**

- The page shows what to photograph: full lines of text, not only equations. If the photos have too few letters, it says so and asks for another one.
- See every shape of a letter, leave out the bad ones, and move the cut between joined letters.
- Arabic vowel marks, if you turn them on.
- Save a handwriting as one file and open it on another computer.

**Text and tables**

- Merged cells, also from Word and HTML files.
- Long words and web addresses go on in the next line.
- Clean the marks out of a pasted text; sums and code stay whole.

**Without an agent**

- Photos can be read by Gemini, OpenAI, Claude or Ollama with your own key. They are then sent to that service. Tried only with made-up answers so far.

**Simpler page**

- Fewer buttons beside the text: what only some texts need appears when a text needs it.
- The page accepts requests only from itself.

## 0.3.0 (27 December 2026)

![A printed diagram becomes pen strokes and handwriting, then one box is moved and all of it is made smaller](assets/picture.gif)

**Diagrams**

- Draw a diagram in your handwriting: steps, a yes or no question, a tree, a cycle, or a free drawing.
- Turn a picture of a diagram into strokes of your pen, on your computer. The agent reads its printed words only if you ask.
- Change any shape, arrow or word on the page itself: move it, resize it, reword it, recolor it. Arrows follow.
- Choose the whole diagram with one click, then move it or make it smaller or larger.

**Writing on the page**

- Click anywhere on the page and type. Enter, extra spaces and undo work as in any editor.
- The page changes while you type in the text field.
- Drag the orange dot of a word to resize it. The rest of the line makes room.
- Make a single word thinner or thicker, lighter or darker.
- Double-click an empty line to add a table, a diagram or a picture of one.

**Paper and pen**

- Three styles: tidy, natural and hurried.
- Some words and letters come out darker, as when the pen is pressed. You choose how much.
- Save photos of the pages, with paper and shadow, beside the PDF.
- Tips for the printed sheet after saving.

**Easier to use**

- The top bar shows only while something is chosen, in one short row on a wide screen. Undo and Redo are always at the top.
- On a phone, the buttons stand together at the bottom of the screen.
- A Help button, an example text, and the ready handwritings on the first screen.
- Photos that cannot be opened or are too small are told at once.
- An attached file is added after your text and no longer replaces it.
- A handwriting can be deleted from the page.
- A notice when the same document is open in two windows.

**More agents**

- It now installs in Codex, Antigravity CLI, GitHub Copilot CLI, OpenCode, Pi and Gemini CLI, not only in Claude Code. Cursor has its own files too, not tried in Cursor yet. The [README](README.md#install) has the command for each.

**Faster**

- Only the words that changed are written again.
- A ready copy of each handwriting is kept, so it opens faster the next time.
- A file the agent has read is not read again.

To update in Claude Code, open `/plugin`, go to **Installed**, choose unhand and press **Update now**. In a terminal: `claude plugin update unhand@unhand`. Your handwritings and documents stay where they are.

## 0.2.0 (26 December 2026)

- Two new ready Arabic handwritings.
- Text of Word, HTML and typed PDF files is read on your computer, in about a second.
- The page keeps its size and does not zoom.

## 0.1.0

- First version: learns a handwriting from photos and writes text, tables and equations with it.

---

<div dir="rtl">

# العربية

## بعد 0.4.0

- أمر واحد يثبّت ما ينقص الجهاز ويفتح الصفحة، على ويندوز وماك ولينكس. جُرّب على ويندوز فقط.
- يعرض ملف README الإضافات الجديدة بمقاطع متحركة ويشرحها خطوة بخطوة.

## النسخة 0.4.0 (30 كانون الأول 2026)

![تُشطب كلمة ويُكتب تصحيحها، ثم تُشطب كلمة خاطئة قبل كلمة أخرى، ويُرسم إطار باليد حول الجواب](assets/correct.gif)

**التصحيح مثل الورق**

- اشطب كلمة واكتب تصحيحها بعدها. وإذا لم تكتب تصحيحاً تُشطب كلمة خاطئة وتُكتب كلمتك بعدها. وللشطب اثنا عشر شكلاً، وكل مرة يُرسم من جديد.
- إطار مرسوم باليد حول الجواب.
- علامات `=` في الخطوات تحت بعضها.

**الورقة**

- ورقتك أنت من صورة أو ملف PDF، بهوامشها وأسطرها.
- اختر عدد الصفحات فيتغير الحجم ليناسبه وتبقى الحروف نفسها.
- لون خاص للعناوين والأسئلة والمعادلات، ويد تتعب مع طول الكتابة، وكلاهما إذا شغّلته فقط.
- ثلاثة أحجام لملف PDF.
- لا تتداخل الأسطر مع بعضها، وتبقى مسافة واضحة بين الكلمات.

**الحروف**

- تعرض الصفحة شكل الصور المطلوبة: أسطر كاملة لا معادلات فقط. وإذا كانت الحروف في الصور قليلة تنبهك وتطلب صورة أخرى.
- شاهد كل أشكال الحرف، واستبعد السيئ منها، وعدّل مكان القص بين الحروف المتصلة.
- الحركات والتنوين إذا شغّلتها.
- احفظ خطك في ملف واحد وافتحه على جهاز آخر.

**النص والجداول**

- خلايا مدموجة، ومن ملفات Word وHTML أيضاً.
- الكلمات الطويلة وروابط المواقع تكمل في السطر التالي.
- تنظيف النص المنسوخ من رموز التنسيق، وتبقى المسائل والأكواد كما هي.

**بدون مساعد**

- يمكن أن يقرأ الصور Gemini أو OpenAI أو Claude أو Ollama بمفتاحك أنت، وعندها تُرسل الصور إلى تلك الخدمة. جُرّب هذا بردود مصطنعة فقط حتى الآن.

**صفحة أبسط**

- أزرار أقل بجانب النص: ما تحتاجه بعض النصوص فقط يظهر عندما يحتاجه النص.
- الصفحة لا تقبل الطلبات إلا من نفسها.

## النسخة 0.3.0 (27 كانون الأول 2026)

![مخطط يُكتب ويوضع على الورقة، ثم يُنقل مستطيل منه فيتبعه سهمه](assets/diagram.gif)

**المخططات**

- ارسم مخططاً بخط يدك: خطوات، أو سؤال بنعم أو لا، أو شجرة، أو دورة، أو رسم حر.
- حوّل صورة مخطط إلى خطوط بقلمك، على جهازك. ولا يقرأ المساعد كلماتها المطبوعة إلا إذا طلبت.
- غيّر أي شكل أو سهم أو كلمة على الورقة نفسها: مكانه وحجمه وكتابته ولونه. والأسهم تتبعه.
- حدد المخطط كله بضغطة واحدة، ثم انقله أو صغّره أو كبّره.

**الكتابة على الورقة**

- اضغط في أي مكان من الورقة واكتب. ويعمل Enter والمسافات والتراجع كما في أي محرر.
- تتغير الورقة وأنت تكتب في حقل النص.
- اسحب النقطة البرتقالية في طرف الكلمة لتغيّر حجمها، وتفسح لها بقية السطر مكاناً.
- اجعل كلمة واحدة أرفع أو أثخن، أو أفتح أو أغمق.
- اضغط مرتين على سطر فارغ لتضيف جدولاً أو مخططاً أو صورة مخطط.

**الورقة والقلم**

- ثلاثة أشكال للخط: مرتّب وطبيعي ومستعجل.
- تظهر بعض الكلمات والحروف أغمق كما يحدث عند الضغط على القلم، وتختار أنت مقدار ذلك.
- احفظ صوراً للصفحات فيها ورق وظل، إلى جانب ملف PDF.
- نصائح للورقة المطبوعة بعد الحفظ.

**استخدام أسهل**

- يظهر الشريط العلوي فقط عندما تحدد شيئاً، في صف واحد قصير على الشاشة العريضة. وزرّا التراجع والإعادة في الأعلى دائماً.
- في الهاتف تجتمع الأزرار في أسفل الشاشة.
- زر مساعدة، ونص للتجربة، والخطوط الجاهزة في أول شاشة.
- تخبرك الصفحة فوراً بالصورة التي لا تُفتح أو الصغيرة.
- يُضاف نص الملف المرفق بعد نصك ولا يحل محله.
- يمكنك حذف خط محفوظ من الصفحة.
- تنبيه عند فتح المستند نفسه في نافذتين.

**في برامج أكثر**

- صارت تُثبَّت في Codex و Antigravity CLI و GitHub Copilot CLI و OpenCode و Pi و Gemini CLI، وليس في Claude Code فقط. ولها ملفات خاصة بـ Cursor لم تُجرَّب فيه بعد. والأوامر كلها في [صفحة الأداة](README.ar.md#التثبيت).

**أسرع**

- لا تُكتب من جديد إلا الكلمات التي تغيرت.
- تُحفظ نسخة جاهزة من كل خط، فيُفتح أسرع في المرة القادمة.
- الملف الذي قرأه المساعد لا يقرؤه مرة ثانية.

للتحديث في Claude Code افتح `/plugin` ثم **Installed**، واختر unhand واضغط **Update now**. أو من الطرفية: `claude plugin update unhand@unhand`. وتبقى خطوطك ومستنداتك في مكانها.

</div>
