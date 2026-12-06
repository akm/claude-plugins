package main

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"testing"
)

// TestMain は、利用者の git の設定と環境がテストの結果を変えないように、GIT_ で始まる環境変数を取り除き、
// 環境変数 HOME を一時ディレクトリに替える。GIT_ で始まる変数を先に取り除くのは、環境変数 GIT_DIR などが
// 設定されたまま実行すると、テストの git が一時ディレクトリではなく、その変数が指すリポジトリにコミットを作るため。
func TestMain(m *testing.M) {
	for _, kv := range os.Environ() {
		if k, _, _ := strings.Cut(kv, "="); strings.HasPrefix(k, "GIT_") {
			os.Unsetenv(k)
		}
	}
	home, err := os.MkdirTemp("", "diffhtml-home")
	if err != nil {
		panic(err)
	}
	for k, v := range map[string]string{
		"HOME":                home,
		"XDG_CONFIG_HOME":     home,
		"GIT_CONFIG_NOSYSTEM": "1",
		"GIT_AUTHOR_NAME":     "t",
		"GIT_AUTHOR_EMAIL":    "t@example.com",
		"GIT_COMMITTER_NAME":  "t",
		"GIT_COMMITTER_EMAIL": "t@example.com",
	} {
		os.Setenv(k, v)
	}
	// 環境変数 GIT_CONFIG_NOSYSTEM は関数 gitEnv が取り除くので、取り除いた後に足すスライスにも入れる
	extraGitEnv = []string{"GIT_CONFIG_NOSYSTEM=1"}
	code := m.Run()
	os.RemoveAll(home)
	os.Exit(code)
}

// ---- マークの読み取り ----

func TestParseMarker(t *testing.T) {
	ok := []struct {
		in   string
		want marker
	}{
		{"review-triage-diff patch run=12 problem=P1 option=A", marker{kind: "patch", run: 12, problem: "P1", option: "A"}},
		{"  review-triage-diff patch run=3 problem=P10 option=H1  ", marker{kind: "patch", run: 3, problem: "P10", option: "H1"}},
		{"review-triage-diff commit cc5f25b2", marker{kind: "commit", sha: "cc5f25b2"}},
	}
	for _, c := range ok {
		got, err := parseMarker(c.in)
		if err != nil {
			t.Errorf("parseMarker(%q) がエラーを返した: %v", c.in, err)
			continue
		}
		if got != c.want {
			t.Errorf("parseMarker(%q) = %+v、期待は %+v", c.in, got, c.want)
		}
	}
	ng := []string{
		"review-triage-diff",
		"review-triage-diff patch run=0 problem=P1 option=A",
		"review-triage-diff patch run=x problem=P1 option=A",
		"review-triage-diff patch problem=P1 run=1 option=A",
		"review-triage-diff patch run=1 problem=P1",
		"review-triage-diff patch run=1 problem=P1 option=A extra=1",
		"review-triage-diff commit",
		"review-triage-diff commit HEAD",
		"review-triage-diff commit cc5f25b2 cc5f25b3",
		"review-triage-diff file a.txt",
		"review-triage-diffpatch run=1 problem=P1 option=A",
		"review-triage-diffcommit cc5f25b2",
	}
	for _, in := range ng {
		if _, err := parseMarker(in); err == nil {
			t.Errorf("parseMarker(%q) がエラーを返さなかった", in)
		}
	}
}

// ---- 差分の HTML ----

func TestRenderDiffEscapesAndClassifies(t *testing.T) {
	diff := "diff --git a/x.html b/x.html\n" +
		"index 1111111..2222222 100644\n" +
		"--- a/x.html\n" +
		"+++ b/x.html\n" +
		"@@ -1,3 +1,3 @@\n" +
		" <p>a & b</p>\n" +
		"-<b>old</b>\n" +
		"+<b>new</b>\n" +
		"\\ No newline at end of file\n"
	got := renderDiff(diff)
	for _, want := range []string{
		`<div class="rt-diff"><pre>`,
		`<span class="rt-file">diff --git a/x.html b/x.html</span>`,
		`<span class="rt-file">--- a/x.html</span>`,
		`<span class="rt-file">+++ b/x.html</span>`,
		`<span class="rt-hunk">@@ -1,3 +1,3 @@</span>`,
		`<span class="rt-ctx"> &lt;p&gt;a &amp; b&lt;/p&gt;</span>`,
		`<span class="rt-del">-&lt;b&gt;<mark>old</mark>&lt;/b&gt;</span>`,
		`<span class="rt-add">+&lt;b&gt;<mark>new</mark>&lt;/b&gt;</span>`,
		`<span class="rt-meta">\ No newline at end of file</span>`,
	} {
		if !strings.Contains(got, want) {
			t.Errorf("出力に %q が無い:\n%s", want, got)
		}
	}
	if strings.Contains(got, "<b>") || strings.Contains(got, "<p>") {
		t.Errorf("差分の中の < がエスケープされていない:\n%s", got)
	}
}

func TestRenderDiffHighlightsJapaneseChange(t *testing.T) {
	diff := "diff --git a/a.md b/a.md\n--- a/a.md\n+++ b/a.md\n@@ -1 +1 @@\n" +
		"-パッチは記録から書き出して渡す。\n" +
		"+パッチは記録から一時ファイルに書き出して渡す。\n"
	got := renderDiff(diff)
	if !strings.Contains(got, `<span class="rt-add">+パッチは記録から<mark>一時ファイルに</mark>書き出して渡す。</span>`) {
		t.Errorf("追加の行の変わった部分が強調されていない:\n%s", got)
	}
	// 削除の行は変わった部分が空なので、強調しない
	if !strings.Contains(got, `<span class="rt-del">-パッチは記録から書き出して渡す。</span>`) {
		t.Errorf("削除の行の形が期待と違う:\n%s", got)
	}
}

func TestRenderDiffPairsInOrderAndSkipsUnrelatedLines(t *testing.T) {
	diff := "diff --git a/a b/a\n--- a/a\n+++ b/a\n@@ -1,3 +1,2 @@\n" +
		"-alpha one\n" +
		"-beta two\n" +
		"-gamma\n" +
		"+alpha ONE\n" +
		"+xyz\n"
	got := renderDiff(diff)
	for _, want := range []string{
		`<span class="rt-del">-alpha <mark>one</mark></span>`,
		`<span class="rt-add">+alpha <mark>ONE</mark></span>`,
		// 共通の部分が無い組は強調しない
		`<span class="rt-del">-beta two</span>`,
		`<span class="rt-add">+xyz</span>`,
		// 組の相手が無い行は強調しない
		`<span class="rt-del">-gamma</span>`,
	} {
		if !strings.Contains(got, want) {
			t.Errorf("出力に %q が無い:\n%s", want, got)
		}
	}
}

func TestRenderDiffHunkLinesStartingWithHeaderWords(t *testing.T) {
	// hunk の中の、--- や +++ で始まる削除や追加の行を、ファイルの見出しとして扱わない
	diff := "diff --git a/a b/a\n--- a/a\n+++ b/a\n@@ -1 +1 @@\n" +
		"--- old rule\n" +
		"+++ new rule\n"
	got := renderDiff(diff)
	if !strings.Contains(got, `<span class="rt-del">-<mark>-- old</mark> rule</span>`) {
		t.Errorf("hunk の中の削除の行がファイルの見出しとして扱われた:\n%s", got)
	}
	if !strings.Contains(got, `<span class="rt-add">+<mark>++ new</mark> rule</span>`) {
		t.Errorf("hunk の中の追加の行がファイルの見出しとして扱われた:\n%s", got)
	}
}

// ---- 記録 YAML のパッチ ----

const testRecord = `runs:
  - plans:
      - problem_id: P1
        option_patches:
          - option: A
            base: abc1234
            patch: |
              diff --git a/a b/a
              --- a/a
              +++ b/a
              @@ -1 +1 @@
              -old
              +new
          - option: B
            no_change: true
      - problem_id: P2
        option_patches:
          - option: A
            covered_by:
              problem_id: P1
              option: A
`

func TestRecordPatch(t *testing.T) {
	rec, err := parseRecord([]byte(testRecord))
	if err != nil {
		t.Fatal(err)
	}
	p, err := rec.patch(marker{kind: "patch", run: 1, problem: "P1", option: "A"})
	if err != nil {
		t.Fatalf("P1 の案 A のパッチを取れなかった: %v", err)
	}
	if !strings.HasPrefix(p, "diff --git a/a b/a\n") || !strings.HasSuffix(p, "+new\n") {
		t.Errorf("パッチの中身が期待と違う: %q", p)
	}
	for _, c := range []struct {
		m    marker
		want string
	}{
		{marker{kind: "patch", run: 2, problem: "P1", option: "A"}, "回"},
		{marker{kind: "patch", run: 1, problem: "P9", option: "A"}, "P9"},
		{marker{kind: "patch", run: 1, problem: "P1", option: "Z"}, "Z"},
		{marker{kind: "patch", run: 1, problem: "P1", option: "B"}, "no_change"},
		{marker{kind: "patch", run: 1, problem: "P2", option: "A"}, "covered_by"},
	} {
		_, err := rec.patch(c.m)
		if err == nil {
			t.Errorf("%+v でエラーにならなかった", c.m)
			continue
		}
		if !strings.Contains(err.Error(), c.want) {
			t.Errorf("%+v のエラーに %q が無い: %v", c.m, c.want, err)
		}
	}
}

// ---- 置き換え全体 ----

type fakeGit map[string]string

func (f fakeGit) show(sha string) (string, error) {
	if d, ok := f[sha]; ok {
		return d, nil
	}
	return "", errString("git show " + sha + " が失敗しました")
}

type errString string

func (e errString) Error() string { return string(e) }

const page = "<!doctype html>\n<html><head><title>t</title>\n</head><body>\n" +
	"<h2>P1</h2>\n<!-- review-triage-diff patch run=1 problem=P1 option=A -->\n" +
	"<h2>commit</h2>\n<!-- review-triage-diff commit abc1234 -->\n" +
	"<!-- ふつうのコメント -->\n</body></html>\n"

func TestFillReplacesMarkersAndInsertsStyleOnce(t *testing.T) {
	rec, err := parseRecord([]byte(testRecord))
	if err != nil {
		t.Fatal(err)
	}
	src := sources{record: rec, git: fakeGit{"abc1234": "diff --git a/c b/c\n--- a/c\n+++ b/c\n@@ -1 +1 @@\n-x\n+y\n"}}
	got, err := fill(page, src)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(got, "review-triage-diff") {
		t.Errorf("マークが残っている:\n%s", got)
	}
	if !strings.Contains(got, "<!-- ふつうのコメント -->") {
		t.Errorf("マークでないコメントが消えた:\n%s", got)
	}
	if !strings.Contains(got, `<span class="rt-add">+<mark>new</mark></span>`) && !strings.Contains(got, `<span class="rt-add">+new</span>`) {
		t.Errorf("案のパッチが入っていない:\n%s", got)
	}
	if !strings.Contains(got, `<span class="rt-file">diff --git a/c b/c</span>`) {
		t.Errorf("コミットの差分が入っていない:\n%s", got)
	}
	if n := strings.Count(got, `id="rt-diff-style"`); n != 1 {
		t.Errorf("<style> の数が %d (期待は 1)", n)
	}
	if strings.Index(got, `id="rt-diff-style"`) > strings.Index(got, "</head>") {
		t.Errorf("<style> が </head> の前に無い:\n%s", got)
	}
	again, err := fill(got, src)
	if err != nil {
		t.Fatal(err)
	}
	if again != got {
		t.Errorf("置き換えた後の HTML にもう一度実行すると、内容が変わった")
	}
}

func TestFillWithoutMarkersStillInsertsStyle(t *testing.T) {
	got, err := fill("<html><head></head><body>x</body></html>", sources{record: &record{}, git: fakeGit{}})
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(got, `id="rt-diff-style"`) {
		t.Errorf("<style> が入っていない:\n%s", got)
	}
}

// TestDiffStyleHasDarkColors は、diffStyle の、色を取りうるプロパティを書いたセレクタのすべてに、ライトとダークの両方の
// 指定があることを確認する。ダークの指定は、mermaid-preview のテンプレートが <html> に付ける属性 data-theme が dark の
// ときだけ適用されるように、:root[data-theme="dark"] を前に付けて書く。色分けにクラスを足したときに、ダークの色を
// 書き忘れて、ダークのページで文字が読めなくなることを防ぐため。規則の読み方と比べ方は、関数 darkColorErrors にある。
func TestDiffStyleHasDarkColors(t *testing.T) {
	css := diffStyle[strings.Index(diffStyle, ">")+1 : strings.Index(diffStyle, "</style>")]
	for _, e := range darkColorErrors(css) {
		t.Error(e)
	}
}

// TestDarkColorErrors は、関数 darkColorErrors が、ライトとダークの指定がそろった CSS で誤りを返さず、そろっていない
// CSS と、色を書いた規則が無い CSS で誤りを返すことを確認する。いまの diffStyle は、同じセレクタの規則がライトと
// ダークのそれぞれで 1 つまでで、ダークの規則の値はどれも色で、色を取りうるプロパティの名前と値に !important も大文字も
// 書かない。そのため TestDiffStyleHasDarkColors だけでは、同じセレクタの規則を合わせる処理や、transparent などの値を
// 宣言として数える処理、関数 colorProperties の !important を除く処理と小文字にする処理を書き換えても、テストが失敗しない。
func TestDarkColorErrors(t *testing.T) {
	const d = `:root[data-theme="dark"] `
	ok := []struct{ name, css string }{
		{"同じセレクタのライトの規則が 2 つ", `.x { color: #111; } .x { background: #fff; } ` + d + `.x { color: #eee; background: #000; }`},
		{"同じセレクタのダークの規則が 2 つ", `.x { color: #111; background: #fff; } ` + d + `.x { color: #eee; } ` + d + `.x { background: #000; }`},
		{"ダークの値が transparent", `.x { background: #fff; } ` + d + `.x { background: transparent; }`},
		{"ライトの値が inherit でダークが色", `.x { color: inherit; } ` + d + `.x { color: #eee; } .y { color: #111; } ` + d + `.y { color: #eee; }`},
		{"ライトの値が inherit !important", `.x { color: inherit !important; } .y { color: #111; } ` + d + `.y { color: #eee; }`},
		{"プロパティの名前が大文字", `.x { Display: block; COLOR: #111; } ` + d + `.x { color: #eee; }`},
		{"ライトの値が大文字の INHERIT", `.x { color: INHERIT; } .y { color: #111; } ` + d + `.y { color: #eee; }`},
	}
	for _, c := range ok {
		if errs := darkColorErrors(c.css); len(errs) > 0 {
			t.Errorf("%s: 誤りが無いはずが、誤りを返した: %q", c.name, errs)
		}
	}
	ng := []struct{ name, css, want string }{
		{"同じセレクタのライトの規則が 2 つで、ダークに片方だけ", `.x { color: #111; } .x { background: #fff; } ` + d + `.x { background: #000; }`, `"color"`},
		{"ダークだけで色を書いたプロパティ", `.x { color: #111; } ` + d + `.x { color: #eee; background: #000; }`, `"background"`},
		{"ダークの規則が無い", `.x { color: #111; }`, `".x"`},
		{"ライトの規則が無い", `.x { color: #111; } ` + d + `.x { color: #eee; } ` + d + `.y { color: #eee; }`, `".y"`},
		{"色を書いた規則が無い", `.x { display: block; } .y { color: inherit; }`, "見つからない"},
	}
	for _, c := range ng {
		errs := darkColorErrors(c.css)
		if !slices.ContainsFunc(errs, func(e string) bool { return strings.Contains(e, c.want) }) {
			t.Errorf("%s: %s を含む誤りを返すはずが、%q を返した", c.name, c.want, errs)
		}
	}
}

// darkColorErrors は、CSS の文字列 css の規則を読み、色を取りうるプロパティを書いたセレクタのすべてに、ライトとダークの
// 両方の指定があるかを確認して、見つけた誤りのメッセージを並べ替えて返す。色を書いた (値が notColorValues に無い) 宣言を
// 持つライトの規則が 1 つも無ければ、規則を読めていないとみなし、そのことを誤りとして返す。
// 色を取らないプロパティを notColorProperties に一覧で持ち、一覧に無いプロパティはすべて色を取りうるものとして扱う
// (関数 colorProperties)。色を取るプロパティや色の書き方を一覧で持つと、一覧に無い書き方 (カスタムプロパティ・
// ベンダー接頭辞など) で書いた色が、ダークの指定が無くても検査されないため。片方のテーマの規則で色を書いた (値が
// notColorValues に無い) プロパティは、もう片方のテーマの同じセレクタの規則でも宣言されていることを確認する。
// もう片方の値は、transparent などの notColorValues の値でもよい。同じセレクタの規則が複数あれば、それらの
// プロパティを合わせて比べる。正規表現 ruleRe は、入れ子の規則とコメントを CSS のとおりには読めず、その後ろに
// 書いた宣言を読まないことがある。diffStyle に入れ子の規則かコメントを足すときは、この関数の規則の読み方も直す。
func darkColorErrors(css string) []string {
	const darkPrefix = `:root[data-theme="dark"] `
	ruleRe := regexp.MustCompile(`([^{}]+)\{([^}]*)\}`)
	light := map[string]ruleProps{}
	dark := map[string]ruleProps{}
	for _, m := range ruleRe.FindAllStringSubmatch(css, -1) {
		sel := strings.TrimSpace(m[1])
		props := colorProperties(m[2])
		if s, ok := strings.CutPrefix(sel, darkPrefix); ok {
			dark[s] = dark[s].add(props)
		} else if len(props.declared) > 0 {
			light[sel] = light[sel].add(props)
		}
	}
	colored := false
	for _, l := range light {
		colored = colored || len(l.colored) > 0
	}
	if !colored {
		return []string{fmt.Sprintf("色を取りうるプロパティを書いたセレクタが見つからない:\n%s", css)}
	}
	var errs []string
	for sel, l := range light {
		if len(l.colored) == 0 {
			continue
		}
		d, ok := dark[sel]
		if !ok {
			errs = append(errs, fmt.Sprintf("セレクタ %q の、色を取りうるプロパティ %q にダークの指定が無い。色を取らないプロパティなら notColorProperties に足す", sel, l.colored))
			continue
		}
		if missing := notIn(l.colored, d.declared); len(missing) > 0 {
			errs = append(errs, fmt.Sprintf("セレクタ %q の、ライトで色を書いたプロパティ %q が、ダークの指定に無い", sel, missing))
		}
	}
	for sel, d := range dark {
		l, ok := light[sel]
		if !ok {
			errs = append(errs, fmt.Sprintf("ダークの指定 %q に、対応するライトの指定が無い", sel))
			continue
		}
		if missing := notIn(d.colored, l.declared); len(missing) > 0 {
			errs = append(errs, fmt.Sprintf("セレクタ %q の、ダークで色を書いたプロパティ %q が、ライトの指定に無い", sel, missing))
		}
	}
	slices.Sort(errs)
	return errs
}

// notColorProperties は、値に色を書けないプロパティ。diffStyle が使うものだけを持つ。色を書けないプロパティを
// diffStyle に足したら、ここにも足す。
var notColorProperties = map[string]bool{
	"border-radius": true, "border-width": true, "border-style": true, "margin": true, "padding": true,
	"overflow": true, "overflow-wrap": true, "white-space": true, "font": true, "font-weight": true,
	"display": true, "min-height": true,
}

// notColorValues は、色を取るプロパティに書いても、ライトとダークで分ける色にならない値。
var notColorValues = map[string]bool{
	"inherit": true, "initial": true, "unset": true, "revert": true, "revert-layer": true,
	"currentcolor": true, "transparent": true, "none": true,
}

// ruleProps は、規則で宣言したプロパティのうち notColorProperties に無いものの名前 (declared) と、そのうち値に色を
// 書いたもの (値が notColorValues に無いもの) の名前 (colored)。どちらも並べ替えて、重複を除く。
type ruleProps struct {
	colored, declared []string
}

// add は、同じセレクタの別の規則のプロパティを合わせる。
func (r ruleProps) add(o ruleProps) ruleProps {
	return ruleProps{colored: union(r.colored, o.colored), declared: union(r.declared, o.declared)}
}

// union は、2 つの名前の配列を合わせ、並べ替えて重複を除く。
func union(a, b []string) []string {
	s := append(slices.Clone(a), b...)
	slices.Sort(s)
	return slices.Compact(s)
}

// notIn は、names のうち、in に無い名前を返す。
func notIn(names, in []string) []string {
	var out []string
	for _, n := range names {
		if !slices.Contains(in, n) {
			out = append(out, n)
		}
	}
	return out
}

// colorProperties は、規則の本体 (波括弧の中) の宣言のうち、プロパティが notColorProperties に無いものを ruleProps に
// まとめる。値は、!important を除いてから notColorValues と比べる。
func colorProperties(body string) ruleProps {
	var r ruleProps
	for _, decl := range strings.Split(body, ";") {
		name, value, ok := strings.Cut(decl, ":")
		if !ok {
			continue
		}
		name = strings.ToLower(strings.TrimSpace(name))
		value = strings.ToLower(strings.TrimSpace(value))
		value = strings.TrimSpace(strings.TrimSuffix(value, "!important"))
		if notColorProperties[name] {
			continue
		}
		r.declared = append(r.declared, name)
		if !notColorValues[value] {
			r.colored = append(r.colored, name)
		}
	}
	return ruleProps{}.add(r)
}

func TestFillReportsAllErrors(t *testing.T) {
	rec, err := parseRecord([]byte(testRecord))
	if err != nil {
		t.Fatal(err)
	}
	in := "<html><head></head><body>\n" +
		"<!-- review-triage-diff patch run=1 problem=P1 option=B -->\n" +
		"<!-- review-triage-diff commit deadbeef -->\n" +
		"<!-- review-triage-diff bogus -->\n" +
		"</body></html>"
	_, err = fill(in, sources{record: rec, git: fakeGit{}})
	if err == nil {
		t.Fatal("エラーにならなかった")
	}
	for _, want := range []string{"no_change", "deadbeef", "bogus"} {
		if !strings.Contains(err.Error(), want) {
			t.Errorf("エラーに %q が無い: %v", want, err)
		}
	}
}

func TestFillInsertsStyleBeforeHeadEndAfterCaseChangingRunes(t *testing.T) {
	// ケルビン記号 (U+212A、3 バイト) は小文字にすると k (1 バイト) になる。</head> の位置を、小文字にした
	// 文字列ではなく元の文字列で求めていることを確認する
	in := "<html><head><title>\u212a\u212a\u212a</title></HEAD><body></body></html>"
	got, err := fill(in, sources{record: &record{}, git: fakeGit{}})
	if err != nil {
		t.Fatal(err)
	}
	want := "<title>\u212a\u212a\u212a</title>" + diffStyle + "</HEAD>"
	if !strings.Contains(got, want) {
		t.Errorf("<style> が </HEAD> の直前に無い:\n%s", got)
	}
}

func TestFillReportsMalformedMarkers(t *testing.T) {
	// 閉じ --> の無いマークと、review-triage-diff の直後に空白の無いマークを、エラーにすることを確認する
	for _, body := range []string{
		"<!-- review-triage-diff commit abcd </body>",
		"<!-- review-triage-diff commit abcd <p>x</p> <!-- review-triage-diff commit abcd -->",
		"<!--review-triage-diffpatch run=1 problem=P1 option=A-->",
	} {
		in := "<html><head></head><body>" + body + "</body></html>"
		if _, err := fill(in, sources{record: &record{}, git: fakeGit{"abcd": "diff --git a/a b/a\n"}}); err == nil {
			t.Errorf("形の誤ったマークでエラーにならなかった: %q", body)
		}
	}
}

func TestFillRequiresHeadEnd(t *testing.T) {
	if _, err := fill("<html><body></body></html>", sources{record: &record{}, git: fakeGit{}}); err == nil {
		t.Error("</head> が無いのにエラーにならなかった")
	}
}

// ---- コマンド全体 (git のリポジトリを使う) ----

func gitIn(t *testing.T, dir string, args ...string) string {
	t.Helper()
	cmd := exec.Command("git", append([]string{"-C", dir}, args...)...)
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("git %s: %v\n%s", strings.Join(args, " "), err, out)
	}
	return strings.TrimSpace(string(out))
}

func TestRunEndToEnd(t *testing.T) {
	repo := t.TempDir()
	gitIn(t, repo, "init", "-q", "-b", "main")
	os.WriteFile(filepath.Join(repo, "a.txt"), []byte("one <tag>\n"), 0o644)
	gitIn(t, repo, "add", "a.txt")
	gitIn(t, repo, "commit", "-q", "-m", "first")
	os.WriteFile(filepath.Join(repo, "a.txt"), []byte("two <tag>\n"), 0o644)
	gitIn(t, repo, "commit", "-q", "-am", "second")
	sha := gitIn(t, repo, "rev-parse", "--short", "HEAD")
	// 利用者の git の設定が差分の形を変えないこと (diff.noprefix と color.ui)
	gitIn(t, repo, "config", "diff.noprefix", "true")
	gitIn(t, repo, "config", "color.ui", "always")

	work := t.TempDir()
	recPath := filepath.Join(work, "rec.yaml")
	os.WriteFile(recPath, []byte(testRecord), 0o644)
	htmlPath := filepath.Join(work, "page.html")
	html := "<html><head></head><body>\n<!-- review-triage-diff commit " + sha + " -->\n" +
		"<!-- review-triage-diff patch run=1 problem=P1 option=A -->\n</body></html>\n"
	os.WriteFile(htmlPath, []byte(html), 0o644)

	if err := run([]string{"-html", htmlPath, "-record", recPath, "-root", repo}); err != nil {
		t.Fatal(err)
	}
	got, _ := os.ReadFile(htmlPath)
	for _, want := range []string{
		`<span class="rt-file">diff --git a/a.txt b/a.txt</span>`,
		`<span class="rt-del">-<mark>one</mark> &lt;tag&gt;</span>`,
		`<span class="rt-add">+<mark>two</mark> &lt;tag&gt;</span>`,
	} {
		if !strings.Contains(string(got), want) {
			t.Errorf("出力に %q が無い:\n%s", want, got)
		}
	}
	if strings.Contains(string(got), "\x1b[") {
		t.Errorf("色の制御文字が入っている:\n%q", got)
	}
}

func TestRunLeavesHTMLUnchangedOnError(t *testing.T) {
	repo := t.TempDir()
	gitIn(t, repo, "init", "-q", "-b", "main")
	work := t.TempDir()
	recPath := filepath.Join(work, "rec.yaml")
	os.WriteFile(recPath, []byte(testRecord), 0o644)
	htmlPath := filepath.Join(work, "page.html")
	html := "<html><head></head><body>\n<!-- review-triage-diff commit 0123abcd -->\n</body></html>\n"
	os.WriteFile(htmlPath, []byte(html), 0o644)

	if err := run([]string{"-html", htmlPath, "-record", recPath, "-root", repo}); err == nil {
		t.Fatal("無いコミットを指すマークでエラーにならなかった")
	}
	got, _ := os.ReadFile(htmlPath)
	if string(got) != html {
		t.Errorf("エラーなのに HTML が変わった:\n%s", got)
	}
	entries, _ := os.ReadDir(work)
	if len(entries) != 2 {
		t.Errorf("作業のディレクトリに一時ファイルが残った: %v", entries)
	}
}

func TestRunIgnoresGitDirOfCaller(t *testing.T) {
	// 呼び出し元の環境変数 GIT_DIR が別のリポジトリを指していても、-root のリポジトリを読む
	repo := t.TempDir()
	gitIn(t, repo, "init", "-q", "-b", "main")
	os.WriteFile(filepath.Join(repo, "a.txt"), []byte("x\n"), 0o644)
	gitIn(t, repo, "add", "a.txt")
	gitIn(t, repo, "commit", "-q", "-m", "first")
	sha := gitIn(t, repo, "rev-parse", "--short", "HEAD")
	other := t.TempDir()
	gitIn(t, other, "init", "-q", "-b", "main")
	t.Setenv("GIT_DIR", filepath.Join(other, ".git"))

	work := t.TempDir()
	recPath := filepath.Join(work, "rec.yaml")
	os.WriteFile(recPath, []byte(testRecord), 0o644)
	htmlPath := filepath.Join(work, "page.html")
	os.WriteFile(htmlPath, []byte("<html><head></head><body><!-- review-triage-diff commit "+sha+" --></body></html>"), 0o644)
	if err := run([]string{"-html", htmlPath, "-record", recPath, "-root", repo}); err != nil {
		t.Fatalf("GIT_DIR があるとエラーになった: %v", err)
	}
}

func TestRunValidatesArguments(t *testing.T) {
	work := t.TempDir()
	f := filepath.Join(work, "f")
	os.WriteFile(f, []byte("x"), 0o644)
	for _, args := range [][]string{
		{},
		{"-html", "rel.html", "-record", f, "-root", work},
		{"-html", f, "-record", filepath.Join(work, "none.yaml"), "-root", work},
		{"-html", f, "-record", f, "-root", filepath.Join(work, "none")},
		{"-html", f, "-record", f, "-root", work, "extra"},
	} {
		if err := run(args); err == nil {
			t.Errorf("引数 %v でエラーにならなかった", args)
		}
	}
}
