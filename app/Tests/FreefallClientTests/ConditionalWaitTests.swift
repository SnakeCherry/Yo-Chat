import Foundation
import Testing
@testable import FreefallClient
import FreefallCore

struct ConditionalWaitTests {
    @Test func missingAppCannotProveAbsence() {
        let (_, entries, complete) = AXSearch.collect(of: nil, mapping: nil, limit: 300, maxNodes: 4000)
        #expect(entries.isEmpty)
        #expect(!complete)
    }

    @Test func olderRepliesDoNotImplyCompleteness() throws {
        let data = Data(#"{"query_id":"q","elements":[]}"#.utf8)
        let reply = try JSONDecoder().decode(AXResult.self, from: data)
        #expect(reply.complete == nil)
    }

    @Test func explicitEnabledStateSurvivesWireFormat() throws {
        var reply = AXResult(queryID: "q", app: "Finder", elements: [true, false, nil].map {
            AXElementInfo(role: "AXButton", title: "Continue", x: 1, y: 2, w: 30, h: 20, enabled: $0)
        })
        reply.complete = true
        let wire = try JSONEncoder().encode(reply)
        let decoded = try JSONDecoder().decode(AXResult.self, from: wire)
        #expect(decoded == reply)
    }
}
