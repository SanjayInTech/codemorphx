// codemorphx/parser/js_parser.js
// -------------------------------------------
// Node.js parser bridge using Acorn + Stage 3
// -------------------------------------------

const fs = require("fs");
const acorn = require("acorn");
const stage3 = require("acorn-stage3");

// Extend Acorn with Stage3 proposal support
const Parser = acorn.Parser.extend(stage3);

function parseCode(code) {
  return Parser.parse(code, {
    ecmaVersion: "latest",
    sourceType: "script",
    locations: true,
  });
}

// If file path provided -> read file
if (process.argv.length > 2) {
  const filePath = process.argv[2];
  try {
    const code = fs.readFileSync(filePath, "utf8");
    const ast = parseCode(code);
    console.log(JSON.stringify(ast, null, 2));
  } catch (err) {
    console.error("File/Parse error:", err.message);
    process.exit(1);
  }
} else {
  // Otherwise read from stdin
  let input = "";
  process.stdin.on("data", (chunk) => {
    input += chunk.toString();
  });
  process.stdin.on("end", () => {
    try {
      const ast = parseCode(input);
      console.log(JSON.stringify(ast, null, 2));
    } catch (err) {
      console.error("Parse error:", err.message);
      process.exit(1);
    }
  });
}
