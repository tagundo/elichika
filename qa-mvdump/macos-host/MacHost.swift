import AppKit
import ApplicationServices
import Darwin
import Metal

func result(_ fields: [String: Any]) {
    let bytes = try! JSONSerialization.data(withJSONObject: fields, options: [.sortedKeys])
    print("MAC_HOST " + String(decoding: bytes, as: UTF8.self))
}

@MainActor
func guiCheck() -> Bool {
    let hasWindowServerSession = CGSessionCopyCurrentDictionary() != nil
    let accessibility = AXIsProcessTrusted()
    let capture = CGPreflightScreenCaptureAccess()
    guard hasWindowServerSession else {
        result(["check": "gui", "session": false, "visible_window": false,
                "accessibility": accessibility, "screen_capture": capture])
        return false
    }
    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)
    app.finishLaunching()
    let window = NSWindow(contentRect: NSRect(x: 80, y: 80, width: 180, height: 100),
                          styleMask: [.titled], backing: .buffered, defer: false)
    window.isReleasedWhenClosed = false
    window.title = "Owned macOS host probe"
    window.orderFrontRegardless()
    defer { window.close() }
    let deadline = Date().addingTimeInterval(3)
    var visible = false
    repeat {
        let options: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
        let windows = CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [[String: Any]] ?? []
        visible = windows.contains { row in
            (row[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value == getpid() &&
            (row[kCGWindowNumber as String] as? NSNumber)?.intValue == window.windowNumber &&
            (row[kCGWindowLayer as String] as? NSNumber)?.intValue == 0
        }
        if !visible { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
    } while !visible && Date() < deadline
    result(["check": "gui", "session": true, "visible_window": visible,
            "accessibility": accessibility, "screen_capture": capture])
    return visible
}

func metalCheck() -> Bool {
    guard let device = MTLCreateSystemDefaultDevice() else {
        result(["check": "metal", "default_device": false, "command_completed": false,
                "exact_readback": false, "stage": "device"])
        return false
    }
    let width = 3
    let height = 2
    let rowStride = 256
    let descriptor = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .rgba8Unorm,
                                                               width: width, height: height,
                                                               mipmapped: false)
    descriptor.storageMode = .private
    descriptor.usage = .renderTarget
    guard let queue = device.makeCommandQueue(), let command = queue.makeCommandBuffer(),
          let target = device.makeTexture(descriptor: descriptor),
          let output = device.makeBuffer(length: rowStride * height, options: .storageModeShared) else {
        result(["check": "metal", "default_device": true, "command_completed": false,
                "exact_readback": false, "stage": "resources"])
        return false
    }
    memset(output.contents(), 0x53, rowStride * height)
    let pass = MTLRenderPassDescriptor()
    pass.colorAttachments[0].texture = target
    pass.colorAttachments[0].loadAction = .clear
    pass.colorAttachments[0].storeAction = .store
    pass.colorAttachments[0].clearColor = MTLClearColor(red: 1, green: 0, blue: 1, alpha: 1)
    guard let render = command.makeRenderCommandEncoder(descriptor: pass) else {
        result(["check": "metal", "default_device": true, "command_completed": false,
                "exact_readback": false, "stage": "render_encoder"])
        return false
    }
    render.endEncoding()
    guard let copy = command.makeBlitCommandEncoder() else {
        result(["check": "metal", "default_device": true, "command_completed": false,
                "exact_readback": false, "stage": "blit_encoder"])
        return false
    }
    copy.copy(from: target, sourceSlice: 0, sourceLevel: 0, sourceOrigin: MTLOrigin(x: 0, y: 0, z: 0),
              sourceSize: MTLSize(width: width, height: height, depth: 1), to: output, destinationOffset: 0,
              destinationBytesPerRow: rowStride, destinationBytesPerImage: rowStride * height)
    copy.endEncoding()
    let done = DispatchSemaphore(value: 0)
    command.addCompletedHandler { _ in done.signal() }
    command.commit()
    let completed = done.wait(timeout: .now() + 8) == .success && command.status == .completed
    if !completed {
        result(["check": "metal", "default_device": true, "command_completed": false,
                "exact_readback": false, "stage": "command", "status": command.status.rawValue])
        return false
    }
    let bytes = output.contents().assumingMemoryBound(to: UInt8.self)
    let expected: [UInt8] = [255, 0, 255, 255]
    let readback = (0..<height).allSatisfy { y in
        (0..<width).allSatisfy { x in
            (0..<4).allSatisfy { c in bytes[y * rowStride + x * 4 + c] == expected[c] }
        }
    }
    result(["check": "metal", "default_device": true, "command_completed": true,
            "exact_readback": readback, "format": "RGBA8Unorm", "samples": width * height,
            "expected_rgba": expected, "gpu_timestamps_present": command.gpuEndTime > command.gpuStartTime])
    return readback
}

if CommandLine.arguments.dropFirst().elementsEqual(["--attach-target"]) {
    print("MAC_HOST_ATTACH_TARGET_READY")
    fflush(stdout)
    for _ in 0..<50 {
        Thread.sleep(forTimeInterval: 0.5)
        print("MAC_HOST_ATTACH_TARGET_PROGRESS")
        fflush(stdout)
    }
    exit(0)
}

let gui = MainActor.assumeIsolated { guiCheck() }
let metal = metalCheck()
exit(gui && metal ? 0 : 1)
