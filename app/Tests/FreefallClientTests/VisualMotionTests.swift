import Testing
@testable import FreefallClient

struct VisualMotionTests {
    func sample(_ level: UInt8) -> [UInt8] {
        var grid = [UInt8](repeating: 80, count: FrameGate.cols * FrameGate.rows)
        for y in 4..<24 {
            for x in 3..<28 { grid[y * FrameGate.cols + x] = level }
        }
        return grid
    }

    @Test func repeatedAnimationStillReportsDamageAndNewTextBreaksIt() {
        var gate = FrameGate()
        for i in 0...5 {
            let rect = gate.feed(sample(i.isMultiple(of: 2) ? 80 : 150), width: 1280, height: 800, time: Double(i)/4)
            #expect(rect != nil)
            #expect(gate.motionOnly == (i >= 4))
        }
        var edit = sample(80)
        edit[30000] = 0
        #expect(gate.feed(edit, width: 1280, height: 800, time: 1.5) != nil)
        #expect(!gate.motionOnly)
    }

    @Test func edgesDetectLowContrastStripes() {
        var gate = FrameGate()
        var stripes = sample(80)
        for y in 4..<24 {
            for x in 3..<28 { stripes[y * FrameGate.cols + x] = (x / 5).isMultiple(of: 2) ? 69 : 91 }
        }
        for i in 0...4 {
            _ = gate.feed(i.isMultiple(of: 2) ? sample(80) : stripes, width: 1280, height: 800, time: Double(i)/4)
        }
        #expect(gate.motionOnly)
    }

    @Test func idleGapGeometryAndLargeChangesAreNeverBackground() {
        var gate = FrameGate()
        for i in 0...4 {
            _ = gate.feed(sample(i.isMultiple(of: 2) ? 80 : 150), width: 1280, height: 800, time: Double(i)/4)
        }
        #expect(gate.motionOnly)
        _ = gate.feed(sample(150), width: 1280, height: 800, time: 4)
        #expect(!gate.motionOnly)
        #expect(gate.feed(sample(150), width: 900, height: 600) == [0, 0, 900, 600])
        for i in 0...5 {
            let grid = [UInt8](repeating: i.isMultiple(of: 2) ? 0 : 255, count: FrameGate.cols * FrameGate.rows)
            _ = gate.feed(grid, width: 900, height: 600, time: Double(i)/4)
            #expect(!gate.motionOnly)
        }
    }
}
