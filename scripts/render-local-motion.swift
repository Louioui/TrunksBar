import Foundation
import CoreGraphics
import ImageIO
import UniformTypeIdentifiers

// Animate existing painted surfaces using spatial masks. No particle overlays.
let args = CommandLine.arguments
let mode = args[1], input = args[2], output = args[3]
let w = 750, h = 250, count = 80
let space = CGColorSpaceCreateDeviceRGB()
let source = CGImageSourceCreateWithURL(URL(fileURLWithPath: input) as CFURL, nil)!
let original = CGImageSourceCreateImageAtIndex(source, 0, nil)!
let context = CGContext(data:nil,width:w,height:h,bitsPerComponent:8,bytesPerRow:w*4,space:space,bitmapInfo:CGImageAlphaInfo.premultipliedLast.rawValue)!
context.draw(original,in:CGRect(x:0,y:0,width:w,height:h))
let pixels = Array(UnsafeBufferPointer(start:context.data!.assumingMemoryBound(to:UInt8.self), count:w*h*4))
func smooth(_ a:Double,_ b:Double,_ v:Double)->Double { let t=max(0,min(1,(v-a)/(b-a))); return t*t*(3-2*t) }
func ellipse(_ x:Double,_ y:Double,_ cx:Double,_ cy:Double,_ rx:Double,_ ry:Double)->Double {
    return 1-smooth(0.45,1,pow((x-cx)/rx,2)+pow((y-cy)/ry,2))
}
try FileManager.default.createDirectory(atPath:output,withIntermediateDirectories:true)
for frame in 0..<count {
    let phase=Double(frame)/Double(count)*Double.pi*2
    var result=pixels
    for y in 0..<h { for x in 0..<w {
        let px=Double(x), py=Double(y), i=(y*w+x)*4
        var dx=0.0, dy=0.0
        switch mode {
        case "satin":
            // Protect the face/arm/torso; only the lower skirt and right fabric move.
            let skirt=smooth(140,190,py)*smooth(185,260,px)
            let wing=smooth(535,610,px)
            let mask=max(skirt,wing)*sin(Double.pi*px/Double(w))*sin(Double.pi*py/Double(h))
            dx=7*mask*sin(phase+py*0.033)
            dy=9*mask*sin(phase+px*0.025)
        case "agave":
            // Leaf movement excludes all three glasses and the stone plinth.
            let mask=ellipse(px,py,395,90,100,90)*(1-smooth(420,435,px))
            dx=4*mask*sin(phase)
            dy=2*mask*sin(phase+0.7)
        default:
            // Two maracas rock in opposite directions, inside their silhouettes.
            let first=ellipse(px,py,400,198,25,31)
            let second=ellipse(px,py,457,164,26,33)
            dx=3.5*(first-second)*sin(phase*4)
            dy=2*(first+second)*sin(phase*4+0.6)
        }
        let sx=max(0,min(Double(w-1),px+dx)), sy=max(0,min(Double(h-1),py+dy))
        let x0=Int(sx), y0=Int(sy), x1=min(w-1,x0+1), y1=min(h-1,y0+1)
        let fx=sx-Double(x0), fy=sy-Double(y0)
        for c in 0..<3 {
            let a=Double(pixels[(y0*w+x0)*4+c])*(1-fx)+Double(pixels[(y0*w+x1)*4+c])*fx
            let b=Double(pixels[(y1*w+x0)*4+c])*(1-fx)+Double(pixels[(y1*w+x1)*4+c])*fx
            result[i+c]=UInt8(max(0,min(255,a*(1-fy)+b*fy)))
        }
    } }
    let provider=CGDataProvider(data:Data(result) as CFData)!
    let image=CGImage(width:w,height:h,bitsPerComponent:8,bitsPerPixel:32,bytesPerRow:w*4,space:space,bitmapInfo:CGBitmapInfo(rawValue:CGImageAlphaInfo.premultipliedLast.rawValue),provider:provider,decode:nil,shouldInterpolate:true,intent:.defaultIntent)!
    let url=URL(fileURLWithPath:output).appendingPathComponent(String(format:"%03d.png",frame))
    let writer=CGImageDestinationCreateWithURL(url as CFURL,UTType.png.identifier as CFString,1,nil)!
    CGImageDestinationAddImage(writer,image,nil)
    precondition(CGImageDestinationFinalize(writer))
}
