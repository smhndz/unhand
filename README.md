<h1 align="center"><img src="assets/cover.png" alt="Cover: on a lined sheet, one line of blue ink goes around a hand, and with the hand gone it goes on and writes the word unhand"></h1>

<p align="center"><b>Your handwriting, learned from photos. Arabic and English.</b></p>

<p align="center">
  <a href="#install"><img src="https://img.shields.io/badge/Claude_Code-plugin-d97757" alt="Claude Code plugin"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0-2f6feb" alt="License: AGPL-3.0"></a>
</p>

<p align="center"><a href="#how-it-works">How it works</a> · <a href="#equations">Equations</a> · <a href="#tables">Tables</a> · <a href="#install">Install</a> · <a href="README.ar.md">العربية</a></p>

Open a page on your computer and add photos of pages you wrote. Your coding agent reads them, the tool cuts out your letters, and from then on you type a text and get it back in your own hand as a PDF.

![Typing a short report, turning it into handwriting, centering the title and coloring a word](assets/demo.gif)

![A quadratic equation solved in Arabic, with a table](assets/equation-ar.png)

*Both are written with the ready handwritings that come with unhand.*

There is no template to print and no AI image model. Letters and signs come from your own pen. Fraction bars, root signs, large brackets and arrows are drawn by the program, as wide as your pen, and so are signs you never wrote if you ask for it.

## How it works

1. **Add photos.** The first time, the page asks for photos and a name. To look around first, try one of the two ready handwritings, Arabic or English. You can save several handwritings, yours or a friend's who agreed.
2. **Answer.** Letters you wrote many times are settled without questions. The page asks only about the rare and unclear ones.
3. **Fill the gaps.** It shows which letters, digits and signs your photos do not have, with a few lines to copy by hand. Take a photo of them and they join your handwriting.
4. **Write.** Type a text or attach a file, and choose the page size, paper, writing size and ink color. If the text has a sign you never wrote, choose what goes there: a similar sign, a simple drawing, an empty space, or your own, written by hand and photographed. In the preview, click a word or drag around several, then use the buttons above the page to color, center or move them. A line can also go down, go up or start a new page, and everything below it moves along.
5. **Save** the PDF. Every document is also kept by itself while you work: the text, the letter shapes, and the words you moved or colored. Next time you find it under your handwritings and go on where you stopped.

![The page: handwriting, text and paper on one side, the written page on the other](assets/page-en.png)

A line at the bottom of the page says what is running and why it takes time. On the author's laptop, a report of 650 words takes about 6 seconds the first time. After that only changed words are written again, in about a second.

Arabic and English can share a line, and numbers and punctuation stay where they belong.

## Equations

Write them as LaTeX between `$` signs, or use the buttons in the page:

```text
$x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}$
```

Fractions, powers, roots, sums, integrals, limits, matrices and Greek letters work, and so do plain x² and √9. An equation with Arabic letters runs from right to left. Equations in a Word file are read too, but not old equation objects.

![Five solved examples: an integral, a system, a limit, a matrix product and a sum](assets/examples-en.png)

## Tables

Press **Table** in the page and fill in the cells, or type the rows yourself:

```text
| No. | Voltage | Current |
|---|---|---|
| 1 | 2 V | 4 mA |
```

![A table of measurements for Ohm's law](assets/table-en.png)

Cells can hold equations. Long cells wrap, a table that fits on one page is kept in one piece, a longer one goes on on the next page, and a mostly Arabic table starts on the right. Tables in Word and HTML files are read too. Merged cells are not supported.

## From Word and web pages

Attach a Word or HTML file and its centered lines, lists and page breaks stay. They show up in the text as short notes, which you can also type yourself:

```text
[center] Lab report
[right] 12 May
--- new page ---
```

Fonts, bold text and pictures are left out.

## Why Arabic is different here

Arabic letters connect, and each one changes shape with its place in the word. unhand cuts connected words at the joins and builds new words from the longest parts you really wrote. If you never wrote ث in the middle of a word but did write ت there, it uses that shape with your own dots.

Each letter keeps all the shapes you gave it. The tool rotates between them and bends each one slightly, so a repeated word does not come out identical.

## Install

Needs Python 3.9 or newer, and `python -m pip install numpy opencv-python-headless pillow pymupdf`. PyMuPDF is optional: it reads typed PDF files in the page.

**Claude Code**

```text
/plugin marketplace add smhndz/unhand
/plugin install unhand@unhand
```

**Codex and other agents** (not tested in Codex yet)

```bash
npx skills add smhndz/unhand
```

Then say: *open unhand*. The page starts in English. Press **العربية** at the top to change it, and it stays that way.

## Good to know

- It has been tried on five photos by one person, four mostly English and one full page of Arabic, on two more photos with a short Arabic line, and on computer-made test pages. Nobody else's hand has been tested at that length.
- Expect a wrong letter now and then, more often in Arabic. On the first three pages, 8 of the 348 samples the tool chose by itself were ones their writer had rejected or corrected. Read the page, and tell the agent which letter is wrong.
- On the Arabic page the agent also had to drop or correct dozens of pieces before the words read well.
- Neat writing with space between the lines works best. Joined-up English and tightly stacked Arabic need more corrections from you.
- Math and Greek signs have been tried only with computer-made sign pages, not yet with signs a person wrote.
- A typed PDF, Word, HTML or text file is read on your computer, usually in about a second. The agent has to be running for photos, scans, and PDF files with equations or columns, which take longer. The text field stays locked until the text is there.
- The ready handwritings were made from one page each, so some letters have a single shape. The Arabic one has no آ, and the page offers ا in its place.
- Arabic vowel marks and tanween are left out.
- Your handwriting and documents stay in `~/.unhand` on your computer. The agent does see the photos you send it.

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

## License

Copyright (C) 2026 [smhndz](https://github.com/smhndz). The code is under the [GNU AGPL 3.0](LICENSE): you may use, change and share it, but a version you share or run for others online must keep this notice and offer its source under the same license. The pages you write with it are yours.

The three ready handwritings, two Arabic and one English, come from open data sets: [SAQR](https://doi.org/10.5281/zenodo.21800018) (CC BY 4.0) and [NIST Special Database 19](https://www.nist.gov/srd/nist-special-database-19). See [their credits](skills/unhand/hands/CREDITS.md).
