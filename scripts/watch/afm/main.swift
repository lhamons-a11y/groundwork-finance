// The watcher's helper for Apple's on-device model (gw 2.0/UPDATES_AND_WATCH.md W8, Rob 2026-11-20).
// It only supplies WORDING for made-up data: merchant lines as a bank prints them. It never decides what a line is
// (spending, refund, transfer) and never sees anything a real person wrote. Free, private, offline.
// Built with the command-line tools alone (no Xcode): plain text out, parsed and checked here and in bench.py.
//
//   echo '{"category":"groceries","count":12}' | scripts/watch/afm/afm
//   -> {"available":true,"lines":["KROGER #0512 CINCINNATI OH", ...]}   or {"available":false,"why":"..."}
import Foundation
import FoundationModels

struct Request: Decodable { let category: String; let count: Int }

func emit(_ obj: [String: Any]) {
    let d = try! JSONSerialization.data(withJSONObject: obj)
    print(String(data: d, encoding: .utf8)!)
}

@main
struct AFM {
    static func main() async {
        let input = FileHandle.standardInput.readDataToEndOfFile()
        guard let req = try? JSONDecoder().decode(Request.self, from: input) else { emit(["available": false, "why": "bad request"]); return }
        guard case .available = SystemLanguageModel.default.availability else {
            emit(["available": false, "why": "\(SystemLanguageModel.default.availability)"]); return
        }
        let n = max(1, min(req.count, 40))
        let prompt = """
        You write test data. Output exactly \(n) lines and nothing else. Each line is one merchant description for \
        \(req.category), exactly as a US bank or credit card statement prints it: capital letters, often a store \
        number, sometimes a city and two-letter state, sometimes a processor prefix such as SQ *, TST*, PAYPAL *, \
        or POS DEBIT. Use different businesses: national chains and small local ones. No amounts, no dates, no \
        numbering, no quotes, no explanation.
        Style examples:
        KROGER #0512 CINCINNATI OH
        SQ *GREEN LEAF CAFE
        TST* MARIOS PIZZA
        POS DEBIT SHELL OIL 57442
        """
        do {
            let s = LanguageModelSession()
            let r = try await s.respond(to: prompt)
            var seen = Set<String>()
            var out: [String] = []
            for raw in r.content.split(whereSeparator: \.isNewline) {
                var l = raw.trimmingCharacters(in: .whitespaces)
                if let m = l.range(of: #"^(\d+[.)]|[-*•])\s+"#, options: .regularExpression) { l.removeSubrange(m) }
                l = l.trimmingCharacters(in: CharacterSet(charactersIn: "\"' "))
                if l.isEmpty || l.count > 60 || l.contains("$") { continue }
                if seen.insert(l).inserted { out.append(l) }
            }
            emit(["available": true, "lines": Array(out.prefix(n))])
        } catch {
            emit(["available": false, "why": "\(error)"])
        }
    }
}
