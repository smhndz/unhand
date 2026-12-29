<h1 align="center"><img src="assets/cover.png" alt="Cover: on a lined sheet, one line of blue ink goes around a hand, and with the hand gone it goes on and writes the word unhand"></h1>

<p align="center"><b>Your handwriting, learned from photos. Arabic and English.</b></p>

<p align="center">
  <a href="#install"><img src="https://img.shields.io/badge/works_in-Claude_Code_%7C_Codex_%7C_Antigravity_%7C_Copilot_%7C_OpenCode_%7C_Pi-d97757" alt="Works in Claude Code, Codex, Antigravity, Copilot, OpenCode and Pi"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0-2f6feb" alt="License: AGPL-3.0"></a>
</p>

<p align="center"><a href="#install">Install</a> · <a href="#how-it-works">How it works</a> · <a href="#equations">Equations</a> · <a href="#tables">Tables</a> · <a href="#diagrams">Diagrams</a> · <a href="CHANGELOG.md">What is new</a> · <a href="README.ar.md">العربية</a></p>

Open a page on your computer and add photos of pages you wrote. Your coding agent reads them, the tool cuts out your letters, and from then on you type a text and get it back in your own hand, with its equations, tables and diagrams, as a PDF or a photo.

![A short story is typed and appears in handwriting beside it. The title is centered and enlarged, one word gets a thicker pen and another turns red](assets/demo.gif)

*The films here are recorded in the real page, in English and Arabic, with the ready handwritings that come with unhand and made-up texts. Waiting is cut short.*

There is no template to print and no AI image model. Letters and signs come from your own pen. Fraction bars, root signs, large brackets, arrows and the lines of tables and diagrams are drawn by the program, as wide as your pen, and so are signs you never wrote if you ask for it.

**New since 0.4:** [one command to install and open it](#one-command), [which photos to take](#how-it-works), [corrections like on paper](#correct-like-on-paper), [merged cells](#merge-cells), [your own paper](#your-own-paper), [fixing letters](#fix-a-letter-or-take-your-handwriting-with-you) and [reading photos without an agent](#without-an-agent).

## Install

### One command

It installs what is missing and opens the page. No Python, packages or agent needed before. Use the same command every time you want to open unhand, and leave the window open while you work.

**Windows**, in PowerShell:

```powershell
irm https://raw.githubusercontent.com/smhndz/unhand/main/start.ps1 | iex
```

**macOS and Linux**, in the terminal:

```bash
curl -LsSf https://raw.githubusercontent.com/smhndz/unhand/main/start.sh | sh
```

The first time it downloads about 200 MB and takes a minute or two. The script gets [uv](https://docs.astral.sh/uv/) if you do not have it, and uv keeps Python and the packages in a folder of its own. Tried on Windows; not yet on macOS or Linux.

Without an agent, you type what each of your photos says, or connect Gemini, OpenAI, Claude or Ollama in the page. The ready handwritings work at once.

### In your coding agent

Here the agent reads your photos for you. Needs Python 3.9 or newer, and `python -m pip install numpy opencv-python-headless pillow pymupdf`. PyMuPDF is optional: it reads typed PDF files in the page, and is needed for a PDF used as your own paper.

**Claude Code**

```text
/plugin marketplace add smhndz/unhand
/plugin install unhand@unhand
```

**Codex**

```bash
codex plugin marketplace add smhndz/unhand
codex plugin add unhand@unhand
```

**Cursor**

```bash
git clone https://github.com/smhndz/unhand "$HOME/.cursor/plugins/local/unhand"
```

Then reload the window.

**Antigravity CLI**

```bash
agy plugin install https://github.com/smhndz/unhand
```

**GitHub Copilot CLI**

```bash
copilot plugin marketplace add smhndz/unhand
copilot plugin install unhand@unhand
```

**OpenCode 2**

```bash
opencode plugin add github:smhndz/unhand
```

**OpenCode 1**  
In `opencode.json`:

```json
{ "plugin": ["unhand@git+https://github.com/smhndz/unhand.git"] }
```

**Pi**

```bash
pi install git:github.com/smhndz/unhand
```

**Gemini CLI**

```bash
gemini extensions install https://github.com/smhndz/unhand
```

**Windsurf, Kimi Code and others**

```bash
npx skills add smhndz/unhand
```

Then say: *open unhand*. The page starts in English. Press **العربية** at the top to change it, and it stays that way.

I have only used it from start to finish in Claude Code. In Codex, Copilot CLI, Antigravity CLI, OpenCode, Pi and Gemini CLI I checked, on Windows, that it installs and that the agent is offered the skill. Cursor and the others are not tried yet.

## How it works

1. **Add photos of full lines of text**, a page for each language you want to write in:

   | Good: lines of Arabic | Good: lines of English | Not enough: only equations |
   |---|---|---|
   | <img src="skills/unhand/scripts/static/guide/arabic.jpg" width="230" alt="A page with seven lines of Arabic writing"> | <img src="skills/unhand/scripts/static/guide/english.jpg" width="230" alt="A page with English sentences and digits"> | <img src="skills/unhand/scripts/static/guide/signs.jpg" width="230" alt="A page with four equations and no sentences"> |

   The tool learns each letter from your photos, so it cannot write text from equations alone. The page shows lines to copy that have nearly every letter, and says so if your photos have too few.

   ![Arabic: the page shows which photos fit, two photos of handwriting are added, the box that says whose handwriting it is gets ticked, and the reading starts](assets/photos.gif)

   The first time, the page asks for photos and a name. It tells you at once if a photo cannot be opened or is too small. To look around first, try one of the three ready handwritings, two Arabic and one English. You can save several handwritings, yours or a friend's who agreed, and delete them again.
2. **Answer.** Letters you wrote many times are settled without questions. The page asks only about the rare and unclear ones.
3. **Fill the gaps.** It shows which letters, digits and signs your photos do not have, with a few lines to copy by hand. Take a photo of them and they join your handwriting.
4. **Write.** Type in the text field, attach a file, or write on the page itself. The page follows while you type. If the text has a sign you never wrote, choose what goes there: a similar sign, a simple drawing, an empty space, or your own, written by hand and photographed.
5. **Save** a PDF to print, or photos of the pages to send.

Every document is kept by itself while you work: the text, the letter shapes, and what you changed in single words. Next time you find it under **Saved work** and go on where you stopped. **Help** at the top explains the page in a few lines.

A line at the bottom of the page says what is running and why it takes time. On the author's laptop, a report of 650 words takes about 6 seconds the first time. After that only changed words are written again, in about a second or less.

Arabic and English can share a line, and numbers and punctuation stay where they belong.

## Write on the page

![Arabic: two lines are typed on an empty part of the page, a word is added to an older line, the title is centered and enlarged, and one word turns green](assets/write.gif)

- **Anywhere:** click on a line, inside a word or on an empty spot, and type. Enter goes down a line, more spaces make a wider gap, and Ctrl+Z takes a step back.
- **A word:** click it, or drag around several. Small buttons appear beside it: color, smaller or larger, thinner or thicker, lighter or darker. Drag the word to move it, or drag the orange dot at its corner to resize it. What no longer fits on its line moves to the next one.
- **The bar at the top** shows only while something is chosen. It names what you chose, and it centers or moves it, sends its line down, up or to a new page with everything below it, chooses the whole line or table, writes the word in another shape, or deletes it.

### Correct like on paper

![English: the word largest is crossed out and smallest is written after it, then a wrong word is crossed out before food, and the answer gets a frame drawn by hand](assets/correct.gif)

1. Click the word, then press **Cross out** in the bar at the top.
2. Type the correction and confirm. The wrong word stays on the page, crossed out, with the right one after it.
3. Or leave the correction empty: a wrong word, taken from the text nearby, is crossed out and your word follows it.

There are twelve kinds of strikes, and no two look the same. In the text field it is `~~wrong~~ right`. To undo it, choose the word again and press **Un-cross**.

**Box answer** draws a frame by hand around the line. In the text field it is `[box]` at its start.

## Equations

Write them as LaTeX between `$` signs, or use the buttons in the page:

```text
$x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}$
```

![English: a quadratic equation is typed as LaTeX and each line appears in handwriting](assets/equation.gif)

Fractions, powers, roots, sums, integrals, limits, matrices and Greek letters work, and so do plain x² and √9. An equation with Arabic letters runs from right to left. Equations in a Word file are read too, but not old equation objects.

To line up the `=` signs of several steps, select their lines and press **Align =** among the equation buttons.

![Five solved examples: an integral, a system, a limit, a matrix product and a sum](assets/examples-en.png)

![A quadratic equation solved in an Arabic text, with a table](assets/equation-ar.png)

## Tables

Double-click an empty line of the page and choose **Table**, or press **Table** beside the text, and fill in the cells. You can also type the rows yourself:

```text
| No. | Voltage | Current |
|---|---|---|
| 1 | 2 V | 4 mA |
```

![Arabic: a double-click on an empty line opens a menu, a table is filled in and put on the page, then centered, and one number turns red](assets/table.gif)

![A table of measurements for Ohm's law](assets/table-en.png)

Cells can hold equations. Long cells wrap, a table that fits on one page is kept in one piece, a longer one goes on on the next page, and a mostly Arabic table starts on the right. Tables in Word and HTML files are read too, with their merged cells.

### Merge cells

![Arabic: a small timetable is filled in, the cell of one lesson is merged with the next one, and the table is put on the page](assets/merge.gif)

Click a cell in the table window and press **Merge with the next cell** or **Merge with the cell below**. **Unmerge** takes it back. In the text field, type `[<]` in a cell that belongs to the one before it, and `[^]` in one that belongs to the one above.

## Diagrams

A double-click on an empty line of the page also offers a diagram, drawn by you or taken from a picture. The same buttons stand beside the text.

### Draw one

![English: a yes or no diagram is filled in by typing, put on the page, one box is dragged and its arrow follows, one text turns red, and the whole diagram is made smaller](assets/diagram.gif)

Choose a ready form (steps, a yes or no question, a tree, a cycle) and type in its shapes, or draw freely. Enter goes to the next shape, and the + beside a shape adds another, joined by an arrow. You see your own handwriting while you type.

### Take one from a picture

![Arabic: a printed diagram becomes pen strokes, its words are written in handwriting, one box is moved, and the whole diagram is made smaller](assets/picture.gif)

The program turns the lines of the picture into strokes of your pen. This happens on your computer, without the agent. Printed words are traced like the rest; one button lets the agent read them, and then they are written in your handwriting.

The picture must be a line drawing, dark on light paper or light on a dark screen: photographs and shaded pictures do not work, and filled shapes become an outline with hatching.

### Change it on the page

- **A part:** click any shape, arrow or word, then drag it, resize it, or change its words, color and pen. Arrows follow a shape that you move.
- **All of it:** click an empty place inside the diagram, or press **Whole diagram**. Then drag it to another place, or drag the orange dot to make it smaller or larger.
- **Edit the diagram** opens it again to add or remove shapes.

## Paper, pen and photo

![English: a letter changes between tidy, natural and hurried, between strong and weak pressure and between white, grid and lined paper, and is saved as a photo with paper and shadow](assets/paper.gif)

- **Style:** tidy, natural or hurried. In the last two, lines lean and bend a little and words differ in size.
- **Pressure:** some words and letters come out darker, as when you press the pen. Choose how much, or none.
- **Paper:** lined, white or grid, in A3, A4, A5 or Letter, with three writing sizes and any ink color.
- **Number of pages:** choose how many pages the text should fill. Size, line spacing and margins change a little, only as far as the text stays readable, and the letters stay the same.
- **Colors by themselves:** titles, questions and equations each in a color of their own, if you turn it on.
- **A hand that gets tired:** the writing grows looser and lighter towards the end, if you turn it on.
- **PDF or photo:** the PDF is for printing. The photo shows the sheet with paper and shadow, for sending. A smaller PDF is one choice away, beside the button. After saving, a window gives tips for the printed sheet; you can turn it off.

### Your own paper

![Arabic: a picture of a lab sheet is added, its margins and lines are set, the text moves onto its lines, and the title turns red](assets/own-paper.gif)

1. Press **Add your paper** under the kinds of paper, and choose a picture or a PDF of an empty sheet.
2. Choose its size, then set the margins, the first line and the space between the lines, as numbers or by dragging the guides on the picture.
3. Press **Save template**. The text moves onto the lines of your sheet, and the sheet stays in the list for the next document.

## From Word and web pages

Attach a file, and its text goes under what you already wrote. Centered lines, lists and page breaks of a Word or HTML file stay. They show up in the text as short notes, which you can also type yourself:

```text
[center] Lab report
[right] 12 May
[at 40] starts 40% of the way from left to right
--- new page ---
```

When a pasted text has marks such as `**bold**`, the page offers to clean them. Sums and code such as `2*3*4` stay as they are.

Fonts, bold text and pictures are left out. A diagram can be added from a picture of it.

## Fix a letter, or take your handwriting with you

![English: the word quick is chosen, the window shows every shape of its letters, and one shape of u is left out](assets/letters.gif)

- **Fix letters**, under your handwriting or in the bar when a word is chosen, shows every shape the tool has of a letter. Leave out one that looks wrong, bring it back, or move the cut between two joined letters.
- **Export** on the first screen saves a handwriting as one `.unhand` file. The photos are not in it, only the cut letters. Open it on another computer with **Import handwriting**. Whoever has the file can write with that hand, so keep it to yourself.

## Without an agent

Reading photos of handwriting needs someone who can see them. That is your coding agent, or a service you choose with the settings button at the top: Google Gemini, OpenAI, Anthropic Claude, or Ollama on your own computer. For the first three you enter a key of your own, and their prices apply.

**Your photos then leave your computer:** they go to the service you chose, under its terms. With Ollama on this computer they stay here. The setting starts on **Automatic**: the agent if one is connected, otherwise the service if you saved a key. Choose **Agent only** to never send anything to a service. Keys are kept as plain text in `~/.unhand/.secrets.json`. This part has been tried only with made-up answers, not yet with a real key.

![English: the settings open, Google Gemini is chosen, a key is entered and saved](assets/provider.gif)

*The key in this film is made up.*

1. Get a key from the service, for example from [Google AI Studio](https://aistudio.google.com/apikey) for Gemini.
2. Press the button with the sliders at the top of the page, beside **Help**.
3. Choose the provider, paste the key, and press **Test connection**, then **Save**. If the test says the model is not found, type the name of a newer one under **Model**.
4. Add your photos as usual. The service reads them.

For Ollama there is no key: it must run on your computer with a model that can see pictures, such as `qwen2.5vl:7b`.

You can also do without any service: open **Type what the photo says yourself** on the reading screen and type the text line by line.

## Why Arabic is different here

Arabic letters connect, and each one changes shape with its place in the word. unhand cuts connected words at the joins and builds new words from the longest parts you really wrote. If you never wrote ث in the middle of a word but did write ت there, it uses that shape with your own dots.

Each letter keeps all the shapes you gave it. The tool rotates between them and bends each one slightly, so a repeated word does not come out identical.

## Good to know

- It has been tried on five photos by one person, four mostly English and one full page of Arabic, on two more photos with a short Arabic line, and on computer-made test pages. Nobody else's hand has been tested at that length.
- Expect a wrong letter now and then, more often in Arabic. On the first three pages, 8 of the 348 samples the tool chose by itself were ones their writer had rejected or corrected. Read the page, and tell the agent which letter is wrong.
- On the Arabic page the agent also had to drop or correct dozens of pieces before the words read well.
- Neat writing with space between the lines works best. Joined-up English and tightly stacked Arabic need more corrections from you.
- Math and Greek signs have been tried only with computer-made sign pages, not yet with signs a person wrote.
- A typed PDF, Word, HTML or text file is read on your computer, usually in about a second. The agent has to be running for photos, scans, and PDF files with equations or columns, which take longer. The text field stays locked until the text is there.
- The ready handwritings were made from one page each, so some letters have a single shape.
- Arabic vowel marks and tanween are left out unless you turn them on; the switch shows when the text has some. Marks you never wrote are drawn by the program.
- A very long word without spaces, such as a web address, goes on in the next line.
- Your handwriting and documents stay in `~/.unhand` on your computer. The agent does see the photos you send it, and pictures or scans you attach as text. If you set up a service instead of the agent, it gets them, see [Without an agent](#without-an-agent). Each file is read once; its text is saved for the next time.

## Use it for your own hand

Learn only your own handwriting, or one whose owner agreed. It is not for signatures or for passing a page off as someone else's. The PDF's properties name unhand as its creator, and there is no promise that a page will pass as pen on paper.

## From the same set

<table>
  <tr>
    <td align="center" width="25%"><a href="https://github.com/smhndz/untouch"><img src="https://raw.githubusercontent.com/smhndz/untouch/main/assets/cover.png" alt="untouch"></a><br><b>untouch</b><br>Keeps the limits you state</td>
    <td align="center" width="25%"><a href="https://github.com/smhndz/unhide"><img src="https://raw.githubusercontent.com/smhndz/unhide/main/assets/cover.png" alt="unhide"></a><br><b>unhide</b><br>Stops hidden errors</td>
    <td align="center" width="25%"><a href="https://github.com/smhndz/unrush"><img src="https://raw.githubusercontent.com/smhndz/unrush/main/assets/cover.png" alt="unrush"></a><br><b>unrush</b><br>Answers before it edits</td>
    <td align="center" width="25%"><a href="https://github.com/smhndz/topout"><img src="https://raw.githubusercontent.com/smhndz/topout/main/assets/cover.png" alt="topout"></a><br><b>topout</b><br>Builds a whole system</td>
  </tr>
</table>

If unhand saved you some trouble, a star helps other people find it.

## License

Copyright (C) 2026 [smhndz](https://github.com/smhndz). The code is under the [GNU AGPL 3.0](LICENSE): you may use, change and share it, but a version you share or run for others online must keep this notice and offer its source under the same license. The pages you write with it are yours.

The three ready handwritings, two Arabic and one English, come from open data sets: [SAQR](https://doi.org/10.5281/zenodo.21800018) (CC BY 4.0) and [NIST Special Database 19](https://www.nist.gov/srd/nist-special-database-19). See [their credits](skills/unhand/hands/CREDITS.md).
