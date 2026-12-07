// Synthetic OCR fixture: not a real purchase.
import AppKit
import Foundation
let destination = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "data/synthetic_receipt.png"
let lines = ["SYNTHETIC DEMO RECEIPT", "NOT A REAL PURCHASE", "", "2% MLK 1GAL        3.79", "LG WHT EGGS DZ     3.19", "ORG BABY SPINACH   2.99", "SUBTOTAL          9.97", "TAX               0.50", "VISA             10.47"]
let width = 1000, height = 750
let rep = NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:width,pixelsHigh:height,bitsPerSample:8,samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,bytesPerRow:0,bitsPerPixel:0)!
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep:rep)
NSColor.white.setFill()
NSRect(x:0,y:0,width:width,height:height).fill()
let attrs: [NSAttributedString.Key:Any] = [.font:NSFont.monospacedSystemFont(ofSize:38,weight:.regular),.foregroundColor:NSColor.black]
for (index,line) in lines.enumerated() { (line as NSString).draw(at:NSPoint(x:55,y:height-100-index*65),withAttributes:attrs) }
NSGraphicsContext.restoreGraphicsState()
try rep.representation(using:.png,properties:[:])!.write(to:URL(fileURLWithPath:destination))
