// Draws the app icon: a lit attic window in a dusk gable.
import Cocoa
let s: CGFloat = 1024
let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 1024, pixelsHigh: 1024, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
func c(_ h: Int) -> NSColor { NSColor(red: CGFloat(h >> 16 & 255) / 255, green: CGFloat(h >> 8 & 255) / 255, blue: CGFloat(h & 255) / 255, alpha: 1) }
let tile = NSBezierPath(roundedRect: NSRect(x: 100, y: 100, width: 824, height: 824), xRadius: 185, yRadius: 185)
c(0xC9DCF3).setFill(); tile.fill(); tile.addClip()
let roof = NSBezierPath()
roof.move(to: NSPoint(x: 40, y: 400)); roof.line(to: NSPoint(x: 512, y: 800)); roof.line(to: NSPoint(x: 984, y: 400)); roof.line(to: NSPoint(x: 984, y: 0)); roof.line(to: NSPoint(x: 40, y: 0)); roof.close()
c(0x262D57).setFill(); roof.fill()
let w = NSRect(x: 382, y: 300, width: 260, height: 260)
c(0xFFC84A).setFill(); NSBezierPath(roundedRect: w, xRadius: 36, yRadius: 36).fill()
c(0x262D57).setFill(); NSRect(x: 500, y: 300, width: 24, height: 260).fill(); NSRect(x: 382, y: 418, width: 260, height: 24).fill()
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
