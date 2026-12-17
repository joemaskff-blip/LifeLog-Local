import Foundation
import NaturalLanguage

enum Similar {
 static func run() throws {
    let input=try JSONDecoder().decode([String].self,from:FileHandle.standardInput.readDataToEndOfFile())
    guard input.count<=32,let model=NLEmbedding.sentenceEmbedding(for:.simplifiedChinese) else{exit(4)}
    let vectors=input.map{model.vector(for:String($0.prefix(180)))}
    let tokens=input.map { text -> Set<String> in
        let chars=Array(text.lowercased().filter{$0.isLetter || $0.isNumber})
        return Set(zip(chars,chars.dropFirst()).map{String([$0.0,$0.1])})
    }
    var edges=[[Int]]()
    for i in vectors.indices {
        guard let a=vectors[i] else {continue}
        for j in 0..<i {
            guard let b=vectors[j],input[i] != input[j] else{continue}
            var ab=0.0,aa=0.0,bb=0.0
            for k in a.indices {ab+=a[k]*b[k];aa+=a[k]*a[k];bb+=b[k]*b[k]}
            if aa*bb>0 {
                let score=Int((100*ab/sqrt(aa*bb)).rounded())
                let shared=tokens[i].intersection(tokens[j]).count
                let overlap=2.0*Double(shared)/Double(max(1,tokens[i].count+tokens[j].count))
                if score>=80 && shared>=3 && overlap>=0.22 {
                    edges.append([i,j,Int((Double(score)*0.4+60*overlap).rounded())])
                }
            }
        }
    }
    // At most 496 edges for 32 inputs. The worker rejects duplicates,
    // unsupported and web-only candidates before the five-result limit.
    FileHandle.standardOutput.write(try JSONEncoder().encode(edges.sorted{$0[2]>$1[2]}))
 }
}
