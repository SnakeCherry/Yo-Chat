/// Classifies a run of local animation. The dense gate remains authoritative
/// for changed rectangles and stale input. Only an advisory bit leaves Swift.
struct VisualMotion {
    private static let w = 96, h = 54
    private var streak = [Int](repeating: 0, count: 48)
    private var lastTime: Double?

    /// Compare 8 x 6 tiles of a 96 x 54 overview. Sobel on the signed
    /// difference equals the difference of the two Sobel gradients.
    mutating func repeated(_ old: [UInt8], _ new: [UInt8], touched: UInt64, time: Double) -> Bool {
        if let lastTime, time <= lastTime || time - lastTime > 0.8 {
            streak = Array(repeating: 0, count: 48)
        }
        lastTime = time
        guard touched != 0, touched.nonzeroBitCount <= 24 else {
            streak = Array(repeating: 0, count: 48)
            return false
        }
        let w = Self.w, h = Self.h
        var delta = [Int](repeating: 0, count: w * h)
        for y in 0..<h {
            let row = ((2 * y + 1) * FrameGate.rows / (2 * h)) * FrameGate.cols
            for x in 0..<w {
                let i = row + (2 * x + 1) * FrameGate.cols / (2 * w)
                delta[y * w + x] = Int(new[i]) - Int(old[i])
            }
        }
        var active = [Int](repeating: 0, count: 48)
        for y in 1..<(h - 1) {
            for x in 1..<(w - 1) {
                let i = y * w + x
                let a = delta[i-w-1], b = delta[i-w], c = delta[i-w+1]
                let d = delta[i-1], f = delta[i+1]
                let g = delta[i+w-1], j = delta[i+w], k = delta[i+w+1]
                let dx = c - a + 2 * (f - d) + k - g
                let dy = g - a + 2 * (j - b) + k - c
                if abs(delta[i]) >= 12 || abs(dx) + abs(dy) >= 80 {
                    active[y / 9 * 8 + x / 12] += 1
                }
            }
        }
        var sustained: UInt64 = 0
        for i in streak.indices {
            let bit = UInt64(1) << i
            streak[i] = touched & bit != 0 && active[i] >= 6 ? min(4, streak[i] + 1) : 0
            if streak[i] == 4 { sustained |= bit }
        }
        // Even one dense sample in a new tile can be a typed character.
        return sustained == touched
    }
}
