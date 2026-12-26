---
name: unhand
description: Learns a person's own handwriting from photos of their writing, Arabic or English, then writes any new text, tables, equations and math signs in that handwriting, in a local web page with a preview and as a PDF. Use when the user wants to open unhand, sends photos of their handwriting and wants it saved, asks to write or print text in their own handwriting, wants a handwritten-looking page or letter from typed text, or wants to add samples or another handwriting.
license: AGPL-3.0-only
---

# unhand

The user works in a page on their own computer. You do the part a program cannot: read their photos. The user has the last word, but do not make them check hundreds of letters.

Run `scripts/unhand.py` from this skill's folder with `python3`, or `python` or `py` on Windows. It needs `numpy`, `opencv-python-headless` and `pillow`; if one is missing, ask before you install it. With `pymupdf` as well, the page reads typed PDF files by itself, in a moment; without it every PDF comes to you.

## Whose handwriting

Learn a handwriting only if it is the user's, or its owner agreed. If you cannot tell, ask once. Do not copy signatures, and do not make a document meant to pass as written by someone else. Never promise that nobody can tell the page was made by a computer.

## 1. Open the page

Do this first, whatever the user asked for:

1. Run `app` in the background. It opens the page in the browser and prints its address. The page starts in English and remembers the language the user picks at its top, so do not set it. Use `--lang ar` or `en` only if the user asks you to change it. If a page is already open, it opens that one again.
2. Run `wait` in the background too. While it runs, the page knows you are there. If your shell cannot notify you when a command ends, run `wait --seconds 500` in the foreground and repeat it.

The page does the rest: the first time it asks for photos and a name, later it lists the saved handwritings and offers a new one. There the user answers about unclear letters, sees which letters and signs are missing, writes the text, chooses what stands in for a missing sign, colors, aligns and moves words, and saves the PDF. Every document is saved by itself and listed on the first screen. It also offers three ready handwritings, `sample-arabic`, `sample-arabic-2` and `sample-english`, for a user who has no photos yet. They belong to other people, so do not add the user's photos to them. If the user already sent photos in the chat, tell them to add the same files in the page, or read them from the chat as in step 2 and skip the page.

`wait` ends when the page needs you and prints what to do. **After each job, run `wait` again**, until it says the page was closed.

- *Photos to read*: do step 2 for each one.
- *Text of a file*: the user picked a picture, a scan or a PDF the page cannot read, and **waits at a locked text field**, so do only this and do it fast. Open all the pictures it names in one step, and in the next step send the text: `text -` takes it from the input, `text FILE` from a UTF-8 file. Do not write a test page or check anything in between. Equations go as LaTeX between `$` signs, tables as rows, with the notes for lines and pages (see step 3). Keep the layout of the original: which lines are centered or on the other side, the numbers of lists, and where a page ends on purpose. Tell the user about drawings or graphs, which are left out.

The line at the bottom of the page shows the user what runs now, your steps included.

## 2. Read photos

For each photo:

1. Look at it. Write what it says to a UTF-8 text file, **one text line for each written line**, exactly as written, with its mistakes and punctuation. If `wait` named a practice text, start from it and check that the user kept the lines. Leave out vowel marks and tanween.
2. If you cannot read a word, ask the user what it is. Do not guess.
3. Run `read PHOTO --text FILE --name NAME`. If the photo shows anything besides the page, pass `--crop x,y,width,height` in pixels of the original photo.
4. If the written lines slope or curve, or the page has tables, side notes or crossed-out words, start **every** text line with a path through the middle of its small letters, in pixels of the original photo:

   ```
   [20,290 420,310 905,350] including instruction sets, addressing modes
   [52,258 168,262] element
   ```

   Two to five points are enough. A table cell is a line of its own. Writing without a path is ignored, so leave out crossed-out words and symbols that cannot be typed. Draw your paths on a copy of the photo and look at it before you run the tool.
5. Read any `skipped` lines in the output, then open the `sheet.png` it names. Each piece has a number and `?` means unsure. Every letter of a piece has its own color: the first is red, then blue, green, orange, purple; grey marks are ignored. If many pieces are wrong, the text and the photo do not match: fix the text or the crop and run it again. Reading the same photo and crop again replaces its old pieces.
6. A line of separate signs, such as `2 + 5 ≤ π`, is written with a space between the signs. The tool then cuts at the gaps, so a sign may have several parts.

Good photos: from straight above, in even light, dark pen, space between the lines. Two or three photos with different words are a good start, and more give each letter more shapes.

Check the sheet yourself before you ask the user anything. For joined Arabic, compare the colors with the letters. If the name is wrong, `fix ID --text ...`. If the piece is smudged or crossed out, `fix ID --skip`. If the name is right but the colors split the letters badly, which is common where letters sit on top of each other (لمـ لحـ نهـ), `fix ID --whole LETTERS` names the badly split ones: they are then used only when the whole piece is written, and the good letters of the piece stay in use. Without letters it counts for all of them.

**After an Arabic photo, run `look --forms --name NAME`** and open every picture it names. Each row is one letter form (alone, start, middle, end), cut out as the writer will use it. This is where most wrong words come from. If a letter carries a bit of its neighbour, lost a part, or reads as another letter, run `fix ID --whole LETTER`, or `fix ID --skip` for a piece of one letter. Then `write` a paragraph of ordinary Arabic with `--preview` and read it.

When all photos are read, run `ready --name NAME`. The page then asks the user only about rare or unclear letters. If the photos cannot be used, run `problem "why, in the user's language" --name NAME`.

When the user says a letter came out wrong, run `look LETTER --name NAME`, open the picture, and drop the bad samples with `fix ID --skip`. A spare sample takes the place of a dropped one.

Without a page, `accept` replaces the questions, and `show --name NAME` lists the missing letters.

## 3. Write without the page

The user normally writes in the page. If they want the PDF from the chat, ask for what they have not said: paper (`white`, `lined`, `grid`) and ink color. Put the text in a UTF-8 file and run:

```
write TEXT --name NAME --out page.pdf --paper lined --color blue --preview page.png
```

`--color` takes blue, black, red, green or `#rrggbb`. `--page` takes a4, a5, a3 or letter. `--spacing`, `--size` and `--margin` are in mm. A line of the text that is only `--- new page ---` or `--- صفحة جديدة ---` starts a new page, and empty lines are kept. `[center]`, `[left]` or `[right]` at the start of a line, in Arabic `[وسط]`, `[يسار]` or `[يمين]`, puts it there; without a note a line starts on the side of its language. `--align left` or `right` puts every line on one side; by default Arabic starts on the right. A new run picks other letter shapes; `--seed N` repeats one.

Look at the preview before you hand over the PDF. Read every word of it, Arabic most of all. If a letter looks wrong, run `look LETTER`, find the bad piece, fix it (`--whole` if only the split is bad) or skip it, and write again. If the tool says a letter has no sample, tell the user. Do not swap in another letter or change their text yourself; the page lets them choose a stand-in.

Equations go between `$` signs as LaTeX, `$$...$$` alone on a line is centered: fractions, powers, indices, roots, sums, integrals, limits, matrices, cases, accents and Greek letters. Plain x², √9 and ½ work too. A formula with Arabic letters runs right to left. Fraction bars, roots, large brackets and arrows are drawn with the pen width of the user; every other sign needs a sample.

Tables are rows under each other, two or more, with the first one for the headings: `| No. | Voltage |`, then `|---|---|`, then `| 1 | 2 V |`. A cell may hold a formula; write `\|` for a bar inside a cell. The lines are drawn with the pen width of the user. Merged cells are not supported: repeat the text or leave the cell empty, and tell the user.

## Privacy

Handwriting is personal. It is kept in `~/.unhand/NAME` on this computer, and the documents of the page in `~/.unhand/.papers`. Do not upload it, commit it or put it in a project folder. `delete --name NAME --yes` removes it, only when the user asks.
