import { useMemo } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  Box,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Typography,
} from "@mui/material";
import { nx } from "../theme";

type Props = {
  content: string;
  inverted?: boolean;
};

type MdBlock =
  | { type: "table"; headers: string[]; rows: string[][] }
  | { type: "markdown"; text: string };

/** Split LLM answer into markdown tables + other markdown blocks. */
function splitBlocks(raw: string): MdBlock[] {
  const lines = (raw || "").replace(/\r\n/g, "\n").split("\n");
  const blocks: MdBlock[] = [];
  let buf: string[] = [];

  const flushText = () => {
    const text = buf.join("\n").trim();
    if (text) blocks.push({ type: "markdown", text });
    buf = [];
  };

  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    const next = lines[i + 1] || "";
    const isTableStart =
      /^\s*\|.+\|\s*$/.test(line) && /^\s*\|?\s*:?-{3,}.*\|\s*$/.test(next);

    if (isTableStart) {
      flushText();
      const tableLines: string[] = [];
      while (i < lines.length && /^\s*\|/.test(lines[i])) {
        tableLines.push(lines[i]);
        i += 1;
      }
      const parsed = parsePipeTable(tableLines);
      if (parsed) blocks.push({ type: "table", ...parsed });
      else buf.push(...tableLines);
      continue;
    }
    buf.push(line);
    i += 1;
  }
  flushText();
  return blocks;
}

function parsePipeTable(lines: string[]): { headers: string[]; rows: string[][] } | null {
  if (lines.length < 2) return null;
  const split = (line: string) =>
    line
      .trim()
      .replace(/^\|/, "")
      .replace(/\|$/, "")
      .split("|")
      .map((c) => c.trim());

  const headers = split(lines[0]).map(stripMd);
  // skip separator line
  const rows = lines.slice(2).map((l) => split(l).map(stripMd));
  if (!headers.length) return null;
  return { headers, rows };
}

function stripMd(s: string): string {
  return s
    .replace(/\*\*(.+?)\*\*/g, "$1")
    .replace(/\*(.+?)\*/g, "$1")
    .replace(/`(.+?)`/g, "$1")
    .trim();
}

export default function ChatMarkdown({ content, inverted = false }: Props) {
  const textColor = inverted ? "#FFFFFF" : nx.text;
  const border = inverted ? "rgba(255,255,255,0.25)" : nx.border;
  const tableHeadBg = inverted ? "rgba(255,255,255,0.12)" : "rgba(124,58,237,0.15)";
  const blocks = useMemo(() => splitBlocks(content), [content]);

  return (
    <Box sx={{ color: textColor, fontSize: 14, lineHeight: 1.55 }}>
      {blocks.map((block, idx) => {
        if (block.type === "table") {
          return (
            <TableContainer
              key={idx}
              sx={{
                mb: 2,
                border: `1px solid ${border}`,
                borderRadius: 2,
                overflowX: "auto",
                bgcolor: inverted ? "rgba(255,255,255,0.06)" : nx.bgElevated,
                boxShadow: "0 4px 14px rgba(0,0,0,0.25)",
              }}
            >
              <Table size="small" stickyHeader>
                <TableHead>
                  <TableRow sx={{ bgcolor: tableHeadBg }}>
                    {block.headers.map((h, hi) => (
                      <TableCell
                        key={hi}
                        sx={{
                          fontWeight: 800,
                          color: inverted ? "#fff" : nx.violet,
                          borderColor: border,
                          whiteSpace: "nowrap",
                          px: 2,
                          py: 1.25,
                          fontSize: 13,
                        }}
                      >
                        {h}
                      </TableCell>
                    ))}
                  </TableRow>
                </TableHead>
                <TableBody>
                  {block.rows.map((row, ri) => (
                    <TableRow
                      key={ri}
                      sx={{
                        "&:nth-of-type(odd)": {
                          bgcolor: inverted ? "rgba(255,255,255,0.04)" : "rgba(255,255,255,0.03)",
                        },
                        "&:hover": {
                          bgcolor: inverted ? "rgba(255,255,255,0.08)" : "rgba(124,58,237,0.1)",
                        },
                      }}
                    >
                      {block.headers.map((_, ci) => (
                        <TableCell
                          key={ci}
                          sx={{
                            color: textColor,
                            borderColor: border,
                            px: 2,
                            py: 1.1,
                            whiteSpace: "nowrap",
                            fontVariantNumeric: "tabular-nums",
                            fontWeight: ci === 0 ? 700 : 500,
                          }}
                        >
                          {row[ci] ?? ""}
                        </TableCell>
                      ))}
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          );
        }

        return (
          <Box
            key={idx}
            sx={{
              mb: 1,
              "& p": { m: 0, mb: 1.1 },
              "& ul, & ol": { m: 0, mb: 1.1, pl: 2.5 },
              "& li": { mb: 0.35 },
              "& strong": { fontWeight: 800 },
              "& h1, & h2, & h3, & h4": { fontWeight: 800, mt: 1, mb: 0.75 },
            }}
          >
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              components={{
                h1: ({ children }) => (
                  <Typography variant="h6" sx={{ fontWeight: 800, color: textColor, mb: 1 }}>
                    {children}
                  </Typography>
                ),
                h2: ({ children }) => (
                  <Typography variant="subtitle1" sx={{ fontWeight: 800, color: textColor, mb: 0.75 }}>
                    {children}
                  </Typography>
                ),
                h3: ({ children }) => (
                  <Typography variant="subtitle2" sx={{ fontWeight: 800, color: textColor, mb: 0.75 }}>
                    {children}
                  </Typography>
                ),
                h4: ({ children }) => (
                  <Typography variant="body1" sx={{ fontWeight: 800, color: textColor, mb: 0.5 }}>
                    {children}
                  </Typography>
                ),
                p: ({ children }) => (
                  <Typography variant="body2" component="p" sx={{ color: textColor, mb: 1.1 }}>
                    {children}
                  </Typography>
                ),
                li: ({ children }) => (
                  <Typography component="li" variant="body2" sx={{ color: textColor }}>
                    {children}
                  </Typography>
                ),
                // Tables already handled by splitter; ignore nested ones here
                table: () => null,
              }}
            >
              {block.text}
            </ReactMarkdown>
          </Box>
        );
      })}
    </Box>
  );
}
