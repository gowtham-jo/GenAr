// generate_docx.js — Renders output/report_content_{run_id}.json into a
// DOCX using docx-js. Pure rendering: no analysis, no LLM calls happen
// here. Table sections (case_index) are rendered as an actual DOCX table
// directly from structured evidence, never passed through prose.
//
// Usage: node generate_docx.js <report_content.json> <output.docx>

const fs = require("fs");
const {
  Document, Packer, Paragraph, TextRun, HeadingLevel, Table, TableRow,
  TableCell, WidthType, ShadingType, BorderStyle, AlignmentType,
} = require("docx");

const [, , inputPath, outputPath] = process.argv;
if (!inputPath || !outputPath) {
  console.error("Usage: node generate_docx.js <report_content.json> <output.docx>");
  process.exit(1);
}

const data = JSON.parse(fs.readFileSync(inputPath, "utf-8"));

function titleParagraph(text) {
  return new Paragraph({
    text,
    heading: HeadingLevel.TITLE,
    spacing: { after: 200 },
  });
}

function sectionHeading(text) {
  return new Paragraph({
    text,
    heading: HeadingLevel.HEADING_1,
    spacing: { before: 300, after: 150 },
  });
}

function bodyParagraphs(text) {
  if (!text) return [new Paragraph({ children: [new TextRun({ text: "(no content)", italics: true })] })];
  return text.split("\n").filter((l) => l.trim().length > 0).map(
    (line) => new Paragraph({ children: [new TextRun(line)], spacing: { after: 150 } })
  );
}

function statusNote(status) {
  const label = { approved: "Approved", flagged: "FLAGGED — pending revision", pending: "PENDING REVIEW" }[status] || status;
  const color = status === "approved" ? "2E7D32" : "C62828";
  return new Paragraph({
    children: [new TextRun({ text: `[Review status: ${label}]`, italics: true, color, size: 18 })],
    spacing: { after: 100 },
  });
}

function caseListingTable(tableData) {
  const rows = tableData.case_listing || [];
  const headers = ["Case ID", "Serious", "Age Group", "Sex", "Country", "Received", "Reactions"];
  // Letter page (12240 DXA) minus 1" margins each side (1440x2) = 9360 DXA usable width.
  const colWidths = [1150, 700, 1450, 650, 1150, 1100, 3160]; // sums to 9360 DXA

  const headerRow = new TableRow({
    tableHeader: true,
    children: headers.map((h, i) => new TableCell({
      width: { size: colWidths[i], type: WidthType.DXA },
      shading: { type: ShadingType.CLEAR, fill: "D9E2F3" },
      children: [new Paragraph({ children: [new TextRun({ text: h, bold: true })] })],
    })),
  });

  const dataRows = rows.slice(0, 200).map((r) => new TableRow({
    children: [
      String(r.safetyreportid), r.is_serious ? "Yes" : "No", r.age_bucket || "",
      r.sex_norm || "", r.country_norm || "", r.receivedate || "", r.reactions || "",
    ].map((val, i) => new TableCell({
      width: { size: colWidths[i], type: WidthType.DXA },
      children: [new Paragraph({ children: [new TextRun({ text: String(val), size: 18 })] })],
    })),
  }));

  const note = rows.length > 200
    ? [new Paragraph({
        children: [new TextRun({
          text: `Showing first 200 of ${rows.length} cases. Full listing available in the underlying data export.`,
          italics: true, size: 18,
        })],
        spacing: { before: 100 },
      })]
    : [];

  return [
    new Table({
      width: { size: 9360, type: WidthType.DXA },
      columnWidths: colWidths,
      rows: [headerRow, ...dataRows],
    }),
    ...note,
  ];
}

const children = [];
children.push(titleParagraph("Periodic Adverse Drug Experience Report (PADER)"));
children.push(new Paragraph({
  children: [new TextRun({ text: "Product: Bisoprolol  |  Report type: " + data.report_type.toUpperCase(), italics: true })],
  spacing: { after: 100 },
}));
children.push(new Paragraph({
  children: [new TextRun({ text: `Generated: ${data.generated_at}  |  Run ID: ${data.run_id}`, italics: true, size: 18, color: "666666" })],
  spacing: { after: 300 },
}));

if (!data.fully_approved) {
  children.push(new Paragraph({
    children: [new TextRun({
      text: `NOTICE: ${data.unapproved_sections.length} section(s) are not yet approved for release: ${data.unapproved_sections.join(", ")}. This document is a DRAFT.`,
      bold: true, color: "C62828",
    })],
    spacing: { after: 200 },
    border: { top: { style: BorderStyle.SINGLE, size: 6, color: "C62828" }, bottom: { style: BorderStyle.SINGLE, size: 6, color: "C62828" } },
  }));
}

for (const section of data.sections) {
  children.push(sectionHeading(section.title));
  children.push(statusNote(section.status));

  if (section.generation_mode === "table" && section.table) {
    children.push(...caseListingTable(section.table));
  } else if (section.generation_mode === "table" && !section.table) {
    children.push(...bodyParagraphs(null));
  } else {
    children.push(...bodyParagraphs(section.text));
  }
}

const doc = new Document({
  sections: [{
    properties: {
      page: {
        size: { width: 12240, height: 15840 }, // US Letter
        margin: { top: 1440, bottom: 1440, left: 1440, right: 1440 }, // 1in margins
      },
    },
    children,
  }],
});

Packer.toBuffer(doc).then((buffer) => {
  fs.writeFileSync(outputPath, buffer);
  console.log(`Wrote ${outputPath}`);
});
