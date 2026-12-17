import AppKit
import ImageIO
import UniformTypeIdentifiers

let size = NSSize(width: 376, height: 108)
struct Cue {
    let line: String
    let label: String
    let hold: Double
    let colour: NSColor
    let symbol: String
    var duration: Double { hold + 0.38 + Double(line.count)*0.015 }
}
func rgb(_ hex: Int, _ alpha: Double = 1) -> NSColor {
    NSColor(srgbRed: Double(hex >> 16)/255, green: Double((hex >> 8)&255)/255,
            blue: Double(hex&255)/255, alpha: alpha)
}
let amber = rgb(0xff885c)
let cues = [
    Cue(line:"Did you mean Claude?", label:"CLARIFY", hold:3.2, colour:amber, symbol:"?"),
    Cue(line:"Opening Claude…", label:"WORKING", hold:1.15, colour:rgb(0x90caff), symbol:""),
    Cue(line:"Claude is ready.", label:"DONE", hold:2.15, colour:rgb(0x6de2bb), symbol:"✓"),
    Cue(line:"Cancelled.", label:"STOPPED", hold:1.8, colour:amber, symbol:"×")
]
let sequence = [0,1,2]
func frame(_ ids: [Int], _ time: Double) -> (Cue, Double)? {
    var t = time
    for id in ids {
        if t < cues[id].duration { return (cues[id], t) }
        t -= cues[id].duration
    }
    return nil
}
func text(_ s: String, _ x: Double, _ y: Double, _ pt: Double, _ weight: NSFont.Weight,
          _ colour: NSColor, _ tracking: Double = 0) -> Double {
    let str = NSAttributedString(string:s, attributes:[.font:NSFont.systemFont(ofSize:pt, weight:weight),
        .foregroundColor:colour, .kern:tracking])
    str.draw(at:NSPoint(x:x,y:y))
    return str.size().width
}
func pill(_ rect: CGRect, _ radius: Double, _ colour: NSColor) {
    colour.setFill()
    NSBezierPath(roundedRect:rect, xRadius:radius,yRadius:radius).fill()
}
// Shared vector drawing for the floating panel and the offline filmstrip.
func paint(_ cue: Cue, _ t: Double, _ reduce: Bool) {
    let g = NSGraphicsContext.current!.cgContext
    g.saveGState()
    defer { g.restoreGState() }
    let fade = min(1,min(t/0.11,(cue.duration-t)/0.22))
    g.setAlpha(max(0,fade))
    g.beginTransparencyLayer(auxiliaryInfo:nil)
    defer { g.endTransparencyLayer() }
    if !reduce { g.translateBy(x:0,y: -5*pow(1-fade,2)) }
    let box = CGRect(x:18,y:19,width:340,height:72)
    let shape = NSBezierPath(roundedRect:box,xRadius:23,yRadius:23)
    g.saveGState()
    g.setShadow(offset:CGSize(width:0,height:-3),blur:13,color:rgb(0x000000,0.35).cgColor)
    rgb(0x14161d,0.96).setFill()
    shape.fill()
    g.restoreGState()
    NSGradient(starting:rgb(0x343743,0.5),ending:rgb(0x181a21,0.1))!.draw(in:shape,angle:-90)
    rgb(0xffffff,0.17).setStroke()
    shape.lineWidth=1
    shape.stroke()
    let c = cue.colour
    let pulse = reduce ? 0.5 : 0.5 + sin(t*4)*0.5
    for (r,a) in [(22.0+pulse*1.4,0.045),(19.0,0.105)] {
        pill(CGRect(x:56-r,y:55-r,width:2*r,height:2*r), r,c.withAlphaComponent(a))
    }
    if cue.symbol.isEmpty {
        for i in -2...2 {
            let h = (reduce ? 0.6 : 0.55+0.45*sin(t*11+Double(i)*1.6))*Double(19-abs(i)*5)+3
            pill(CGRect(x:54.5+Double(i)*4.6,y:55-h/2,width:3,height:h),1.5,c)
        }
    } else {
        let check = cue.symbol=="✓"
        _ = text(cue.symbol,check ? 46 : 49,41.5,22,.semibold,c)
    }
    _ = text(cue.label,92,61,10,.bold,c,1.35)
    _ = text("PREVIEW",288,61,9,.semibold,rgb(0xa9adba),1)
    let n = reduce ? cue.line.count : min(cue.line.count,max(0,Int((t-0.07)/0.015)))
    let w = text(String(cue.line.prefix(n)),91,33,19,.medium,rgb(0xfafafa))
    if n < cue.line.count { pill(CGRect(x:93+w,y:36,width:2,height:19),1,c) }
}

final class Caption: NSView {
    var current: (Cue,Double)?
    override func draw(_ dirtyRect: NSRect) {
        NSGraphicsContext.current!.cgContext.clear(bounds)
        if let (cue,t) = current {
            paint(cue,t,NSWorkspace.shared.accessibilityDisplayShouldReduceMotion)
        }
    }
}

final class Preview: NSObject, NSApplicationDelegate {
    let panel = NSPanel(contentRect:NSRect(origin:.zero,size:size),
        styleMask:[.borderless,.nonactivatingPanel],backing:.buffered,defer:false)
    let caption = Caption(frame:NSRect(origin:.zero,size:size))
    var status: NSStatusItem!
    var timer: Timer?
    var start = 0.0
    var active = sequence
    var top = false
    func applicationDidFinishLaunching(_ note: Notification) {
        panel.isOpaque=false
        panel.backgroundColor = .clear
        panel.hasShadow=false
        panel.level = .floating
        panel.ignoresMouseEvents=true
        panel.hidesOnDeactivate=false
        panel.sharingType = .none
        panel.contentView=caption
        status=NSStatusBar.system.statusItem(withLength:NSStatusItem.variableLength)
        status.button?.title="◉ Preview"
        let menu=NSMenu()
        for (i,title) in ["Replay conversation", "Did you mean Claude?", "Opening Claude…",
                          "Claude is ready.", "Interrupt with Cancelled", "Move to top or bottom",
                          "Hide caption", "Quit preview"].enumerated() {
            if [1,5,7].contains(i) { menu.addItem(.separator()) }
            let item = menu.addItem(withTitle:title,action:#selector(choose(_:)),keyEquivalent:"")
            item.tag=i
            item.target=self
        }
        status.menu=menu
        play(sequence)
    }
    @objc func choose(_ sender:NSMenuItem) {
        switch sender.tag {
        case 0: play(sequence)
        case 1...4: play([sender.tag-1])
        case 5: top.toggle(); play(sequence)
        case 6: stop()
        default: NSApp.terminate(nil)
        }
    }
    func stop() {
        timer?.invalidate()
        timer=nil
        panel.orderOut(nil)
    }
    func play(_ ids:[Int]) {
        stop()
        guard let screen = NSScreen.screens.first(where:{$0.frame.contains(NSEvent.mouseLocation)}) ?? NSScreen.main else {return}
        let rect=screen.visibleFrame
        panel.setFrameOrigin(NSPoint(x:rect.midX-size.width/2,y:top ? rect.maxY-size.height-14 : rect.minY+22))
        active=ids
        start=ProcessInfo.processInfo.systemUptime
        caption.current=frame(ids,0)
        caption.needsDisplay=true
        panel.orderFrontRegardless()
        let clock=Timer(timeInterval:1/60,target:self,selector:#selector(tick),userInfo:nil,repeats:true)
        RunLoop.main.add(clock,forMode:.common)
        timer=clock
    }
    @objc func tick() {
        let elapsed=ProcessInfo.processInfo.systemUptime-start
        guard let value=frame(active,elapsed) else {stop();return}
        caption.current=value
        caption.needsDisplay=true
    }
}

func export(_ filename: String) {
    let movie=filename.hasSuffix(".gif")
    let count=movie ? Int(sequence.map{cues[$0].duration}.reduce(0,+)*25)+12 : 1
    let format=movie ? UTType.gif : UTType.png
    let dest=CGImageDestinationCreateWithURL(URL(fileURLWithPath:filename) as CFURL,format.identifier as CFString,count,nil)!
    if movie {
        CGImageDestinationSetProperties(dest,[kCGImagePropertyGIFDictionary:[kCGImagePropertyGIFLoopCount:0]] as CFDictionary)
    }
    for i in 0..<count {
        autoreleasepool {
            let b=NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:752,pixelsHigh:216,bitsPerSample:8,samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,bytesPerRow:0,bitsPerPixel:0)!
            NSGraphicsContext.saveGraphicsState()
            let ctx=NSGraphicsContext(bitmapImageRep:b)!
            NSGraphicsContext.current=ctx
            ctx.cgContext.scaleBy(x:2,y:2)
            NSGradient(starting:rgb(0x385467),ending:rgb(0x8e879a))!.draw(in:CGRect(origin:.zero,size:size),angle:12)
            if let (cue,t)=frame(sequence,movie ? Double(i)/25 : 1) {paint(cue,t,false)}
            NSGraphicsContext.restoreGraphicsState()
            let opts=[kCGImagePropertyGIFDictionary:[kCGImagePropertyGIFDelayTime:0.04]]
            CGImageDestinationAddImage(dest,b.cgImage!,movie ? opts as CFDictionary : nil)
        }
    }
    precondition(CGImageDestinationFinalize(dest))
}

if CommandLine.arguments.contains("--render") {
    export("caption.png")
    export("caption.gif")
} else {
    let app=NSApplication.shared
    let delegate=Preview()
    app.setActivationPolicy(.accessory)
    app.delegate=delegate
    app.run()
}
