import Foundation
import Testing
@testable import FreefallApp

@MainActor
struct LaunchWakeTests {
    @Test func waitsForSpeechAndHonoursOff() {
        let suite = "launch-wake-" + UUID().uuidString
        let store = UserDefaults(suiteName: suite)!
        defer { store.removePersistentDomain(forName: suite) }
        let state = AppState(store: store)
        #expect(state.handsFreeAtLaunch)
        state.status = .connected
        state.startLaunchWakeIfReady()
        #expect(state.launchWakePending)
        state.setHandsFree(false)
        state.services = ["speech": "ready"]
        state.startLaunchWakeIfReady()
        #expect(!state.launchWakePending)
        #expect(state.wakeToken == nil)
        state.handsFreeAtLaunch = false
        #expect(!AppState(store: store).handsFreeAtLaunch)
    }

    @Test func quietSessionConsumesAttemptWithoutOpeningMic() {
        let state = AppState(store: UserDefaults(suiteName: UUID().uuidString)!)
        state.quietSessions = true
        state.services = ["speech": "ready"]
        state.startLaunchWakeIfReady()
        #expect(state.launchWakePending)
        state.status = .connected
        state.startLaunchWakeIfReady()
        #expect(!state.launchWakePending)
        #expect(state.wakeToken == nil)
    }
}
