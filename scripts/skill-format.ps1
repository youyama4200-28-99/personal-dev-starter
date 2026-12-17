#requires -Version 7.0
# 配布するファイルのサブセットだけを受理する。汎用 YAML パーサーには用いない。
function Assert-StarterSkillFormat([string] $name, [string] $body, [string] $yaml) {
    $dir = $name
    $escapedName = [regex]::Escape($name)
    if ($body -cnotmatch "\A---\r?\nname: $escapedName\r?\ndescription: \p{L}[^:#\p{Cc}\u2028\u2029]*\r?\n(?:license: Apache-2\.0\r?\n)?---\r?\n(?s:\s*\S)") {
        throw "スキル定義の不備 $dir"
    }
    # 配布版の固定形式だけを受理する。キー順・2スペースのインデントを固定し、
    # 非空の引用符付き1行文字列、明示指定設定、任意の末尾改行を許す。
    # エスケープ、コメント、追加キー、複数文書は受理しない。
    $yamlPattern = '\Ainterface:\r?\n' +
        '  display_name: "(?=\S)[^"\\\p{Cc}\u0085\u2028\u2029]+"\r?\n' +
        '  short_description: "(?=\S)[^"\\\p{Cc}\u0085\u2028\u2029]+"\r?\n' +
        '  default_prompt: "\$' + $escapedName + ' (?=\S)[^"\\\p{Cc}\u0085\u2028\u2029]+"\r?\n' +
        'policy:\r?\n  allow_implicit_invocation: false(?:\r?\n)?\z'
    if ($yaml -cnotmatch $yamlPattern) { throw "起動設定の構造または明示指定の不備 $dir" }
}
