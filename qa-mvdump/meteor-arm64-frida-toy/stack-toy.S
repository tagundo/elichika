.text
.p2align 2
.global meteor_toy_parent
.type meteor_toy_parent,%function
meteor_toy_parent:
    // Plant a known synthetic residue before either observation point.
    sub x9, sp, #0xac
    str w0, [x9]
    mov w10, #0x4b31
    dup v21.4s, w10
    dup v22.4s, w10
    dup v23.4s, w10

.global meteor_toy_early
.type meteor_toy_early,%function
meteor_toy_early:
    nop
    nop
    nop
    nop

    sub sp, sp, #0x290
    // Same relative original-stack and postmix-SP geometry as the fixture.
    ldr w8, [sp, #0x1e4]
    and w8, w8, #0x7fffff

.global meteor_toy_late
.type meteor_toy_late,%function
meteor_toy_late:
    ucvtf s23, w8
    nop
    nop
    nop
    fcvtzu w0, s23
    add sp, sp, #0x290
    ret
.size meteor_toy_parent, .-meteor_toy_parent
.section .note.GNU-stack,"",%progbits
