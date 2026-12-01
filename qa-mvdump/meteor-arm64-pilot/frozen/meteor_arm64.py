"""Pinned generic ARM64 register helpers used by the owned toy."""

from struct import pack, unpack_from

from linux_stop import NT_ARM_HW_BREAK, get_regset, need, set_arm_break_slot0

EXEC4_EL0=(0xf<<5)|(0<<3)|(2<<1)|1

ARM_GPR_BYTES=34*8

ARM_DEBUG_BYTES=8+16*16

def arm_gprs(raw):
    need(isinstance(raw,bytes) and len(raw)==ARM_GPR_BYTES,'unsupported Linux AArch64 user_pt_regs layout')
    fields=unpack_from('<34Q',raw)
    return {'pc':fields[32], 'sp':fields[31], **{f'x{i}':fields[i] for i in range(31)}}

def arm_slots(raw):
    need(isinstance(raw,bytes) and 24<=len(raw)<=ARM_DEBUG_BYTES and len(raw)%16==8,
         'unsupported Linux AArch64 debug regset length')
    info,pad=unpack_from('<II',raw)
    cap=info&0xff
    need(1<=cap<=16 and pad==0 and len(raw)>=8+16*cap,'no authenticated ARM hardware breakpoint slot')
    slots=tuple(unpack_from('<QII',raw,8+16*i) for i in range(cap))
    need(all(pad==0 for _,_,pad in slots),'unknown ARM hardware slot padding')
    return slots

def slot0_patch(raw,address,*,enabled):
    arm_slots(raw)
    need(type(address) is int and address>=0 and address<1<<48 and address%4==0 and (address>0 or not enabled),
         'hardware breakpoint PC is not an exact aligned application address')
    # Linux accepts a prefix update. Upstream hardware-breakpoint regset
    # setter ignores those first eight resource-info/padding bytes.
    return raw[:8]+pack('<QII',address,EXEC4_EL0 if enabled else 0,0)

class ArmSlot0:
    def __init__(self, tid, *, get=get_regset, set_slot=set_arm_break_slot0):
        self.tid,self.get,self.set_slot=tid,get,set_slot
        self.original=self.get(self.tid,NT_ARM_HW_BREAK,ARM_DEBUG_BYTES)
        self.before=arm_slots(self.original)
        need(self.before[0]==(0,0,0) and all(not ctrl&1 for _,ctrl,_ in self.before),
             'one pristine slot and an inactive hardware execution regset are required')
        self.address=None
        self.dirty=False

    def arm(self,address):
        config=slot0_patch(self.original,address,enabled=True)
        self.address=address
        self.dirty=True
        self.set_slot(self.tid,config)
        rows=arm_slots(self.get(self.tid,NT_ARM_HW_BREAK,ARM_DEBUG_BYTES))
        need(rows==((address,EXEC4_EL0,0),*self.before[1:]),'kernel armed hardware breakpoint metadata differs')

    def restore(self):
        if not self.dirty:
            return
        self.set_slot(self.tid,slot0_patch(self.original,self.address,enabled=False))
        self.set_slot(self.tid,slot0_patch(self.original,0,enabled=False))
        rows=arm_slots(self.get(self.tid,NT_ARM_HW_BREAK,ARM_DEBUG_BYTES))
        # ARM64 rebuilds address/length/privilege for an allocated event even
        # when disabled. The empty slot's flag can therefore remain allocated,
        # but the application's address and active debugger state are cleared.
        need(rows[0] in ((0,0,0),(0,EXEC4_EL0&~1,0)) and rows[1:]==self.before[1:],
             'kernel did not clear and disable the selected ARM slot')
        self.dirty=False
