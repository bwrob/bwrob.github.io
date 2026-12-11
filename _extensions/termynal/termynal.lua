-- Pandoc/Quarto Lua filter for Termynal animated terminal blocks.
--
-- Supports both:
--   1. HTML comment marker before a fenced code block:
--        <!-- termynal -->
--        <!-- termynal: {title: "python", prompt_literal_start: ["$", ">>>"], buttons: "macos"} -->
--   2. Native Quarto code-block class & attributes:
--        ```{.console .termynal title="python" prompt="$,>>>" buttons="macos"}

local has_termynal = false

local function escape_attr(str)
  return (str
    :gsub("&", "&amp;")
    :gsub('"', "&quot;")
    :gsub("<", "&lt;")
    :gsub(">", "&gt;"))
end

local function escape_html(str)
  return (str
    :gsub("&", "&amp;")
    :gsub("<", "&lt;")
    :gsub(">", "&gt;"))
end

local SAFE_INLINE_TAGS = { "b", "strong", "i", "em", "u", "code" }

local function escape_output_html(str)
  local escaped = escape_html(str)
  for _, tag in ipairs(SAFE_INLINE_TAGS) do
    escaped = escaped:gsub("&lt;" .. tag .. "&gt;", "<" .. tag .. ">")
    escaped = escaped:gsub("&lt;/" .. tag .. "&gt;", "</" .. tag .. ">")
  end
  escaped = escaped:gsub("&lt;br%s*/?&gt;", "<br/>")
  return escaped
end

local function trim(str)
  return (str:gsub("^%s+", ""):gsub("%s+$", ""))
end

local function split_lines(text)
  local lines = {}
  local start = 1
  while true do
    local nl = text:find("\n", start, true)
    if not nl then
      table.insert(lines, text:sub(start))
      break
    end
    table.insert(lines, text:sub(start, nl - 1))
    start = nl + 1
  end
  return lines
end

-- Parse inline config from `<!-- termynal: {...} -->`
local function parse_comment_marker(raw_text)
  local body = raw_text:match("^%s*<!%-%-%s*termynal%s*(.-)%s*%-%->%s*$")
  if not body then
    return nil
  end

  local cfg = {
    title = "bash",
    buttons = "macos",
    prompts = { "$" },
  }

  local json_like = body:match("^:%s*(%b{})%s*$")
  if not json_like then
    return cfg
  end

  local title = json_like:match('title%s*:%s*"([^"]*)"')
    or json_like:match("title%s*:%s*'([^']*)'")
  if title then
    cfg.title = title
  end

  local buttons = json_like:match('buttons%s*:%s*"([^"]*)"')
    or json_like:match("buttons%s*:%s*'([^']*)'")
  if buttons then
    cfg.buttons = buttons
  end

  local prompts_raw = json_like:match("prompt_literal_start%s*:%s*(%b[])")
  if prompts_raw then
    local prompts = {}
    for p in prompts_raw:gmatch('"([^"]+)"') do
      table.insert(prompts, p)
    end
    for p in prompts_raw:gmatch("'([^']+)'") do
      table.insert(prompts, p)
    end
    if #prompts > 0 then
      cfg.prompts = prompts
    end
  end

  return cfg
end

local function parse_block_attrs(attrs)
  local cfg = {
    title = attrs["title"] or "bash",
    buttons = attrs["buttons"] or "macos",
    prompts = { "$" },
    start_delay = attrs["start-delay"],
    type_delay = attrs["type-delay"],
    line_delay = attrs["line-delay"],
    cursor = attrs["cursor"],
  }
  if attrs["prompt"] then
    local prompts = {}
    for p in attrs["prompt"]:gmatch("[^,]+") do
      local cleaned = trim(p)
      if cleaned ~= "" then
        table.insert(prompts, cleaned)
      end
    end
    if #prompts > 0 then
      cfg.prompts = prompts
    end
  end
  return cfg
end

local function match_prompt(line, prompts)
  for _, p in ipairs(prompts) do
    local prefix = p .. " "
    if line:sub(1, #prefix) == prefix then
      return p, line:sub(#prefix + 1)
    end
    if line == p then
      return p, ""
    end
  end
  return nil, nil
end

local function render_termynal_html(code_text, cfg)
  local lines = split_lines(code_text)
  local spans = {}
  local i = 1

  while i <= #lines do
    local line = lines[i]
    local prompt, rest = match_prompt(line, cfg.prompts)

    if prompt then
      -- Collect backslash-continued multiline input
      local parts = { rest }
      while parts[#parts]:sub(-1) == "\\" and i < #lines do
        i = i + 1
        table.insert(parts, lines[i])
      end
      local full_cmd = table.concat(parts, "\n")
      table.insert(
        spans,
        string.format(
          '<span data-ty="input" data-ty-prompt="%s">%s</span>',
          escape_attr(prompt),
          escape_html(full_cmd)
        )
      )
    elseif line:match("^# ") or line == "#" then
      table.insert(
        spans,
        string.format(
          '<span class="termynal-comment" data-ty>%s</span>',
          escape_html(line)
        )
      )
    elseif line:match("^%-%-%->%s*(%d+)%%?%s*$") then
      local pct = line:match("^%-%-%->%s*(%d+)%%?%s*$")
      table.insert(
        spans,
        string.format(
          '<span data-ty="progress" data-ty-progressPercent="%s"></span>',
          escape_attr(pct)
        )
      )
    else
      -- Output line: escape raw `<`/`&` (e.g. `<class 'int'>`) while preserving safe inline tags
      table.insert(spans, string.format("<span data-ty>%s</span>", escape_output_html(line)))
    end

    i = i + 1
  end

  local btn_attr = cfg.buttons == "windows" and "data-ty-windows" or "data-ty-macos"
  local extra = {}
  if cfg.start_delay then
    table.insert(extra, string.format('data-ty-startDelay="%s"', escape_attr(cfg.start_delay)))
  end
  if cfg.type_delay then
    table.insert(extra, string.format('data-ty-typeDelay="%s"', escape_attr(cfg.type_delay)))
  end
  if cfg.line_delay then
    table.insert(extra, string.format('data-ty-lineDelay="%s"', escape_attr(cfg.line_delay)))
  end
  if cfg.cursor then
    table.insert(extra, string.format('data-ty-cursor="%s"', escape_attr(cfg.cursor)))
  end
  local extra_str = #extra > 0 and (" " .. table.concat(extra, " ")) or ""

  return string.format(
    '<div class="termy" data-termynal %s data-ty-title="%s"%s>\n%s\n</div>',
    btn_attr,
    escape_attr(cfg.title),
    extra_str,
    table.concat(spans, "\n")
  )
end

function Blocks(blocks)
  if not FORMAT:match("html") then
    return blocks
  end

  local out = pandoc.List()
  local i = 1
  while i <= #blocks do
    local blk = blocks[i]
    local next_blk = blocks[i + 1]

    if blk.t == "RawBlock" and blk.format == "html" and next_blk and next_blk.t == "CodeBlock" then
      local cfg = parse_comment_marker(blk.text)
      if cfg then
        has_termynal = true
        out:insert(pandoc.RawBlock("html", render_termynal_html(next_blk.text, cfg)))
        i = i + 2
        goto continue
      end
    end

    if blk.t == "CodeBlock" and blk.classes:includes("termynal") then
      has_termynal = true
      local cfg = parse_block_attrs(blk.attributes)
      out:insert(pandoc.RawBlock("html", render_termynal_html(blk.text, cfg)))
      i = i + 1
      goto continue
    end

    out:insert(blk)
    i = i + 1
    ::continue::
  end

  return out
end

function Pandoc(doc)
  if has_termynal and quarto and quarto.doc and quarto.doc.add_html_dependency then
    quarto.doc.add_html_dependency({
      name = "termynal",
      version = "1.0.0",
      stylesheets = { "termynal.css" },
      scripts = { "termynal.js" },
    })
  end
  return doc
end
