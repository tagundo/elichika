import com.android.tools.smali.dexlib2.DexFileFactory;
import com.android.tools.smali.dexlib2.Opcode;
import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.builder.MutableMethodImplementation;
import com.android.tools.smali.dexlib2.builder.instruction.BuilderInstruction35c;
import com.android.tools.smali.dexlib2.iface.Annotation;
import com.android.tools.smali.dexlib2.iface.AnnotationElement;
import com.android.tools.smali.dexlib2.iface.ClassDef;
import com.android.tools.smali.dexlib2.iface.Method;
import com.android.tools.smali.dexlib2.iface.instruction.FiveRegisterInstruction;
import com.android.tools.smali.dexlib2.iface.instruction.Instruction;
import com.android.tools.smali.dexlib2.iface.instruction.NarrowLiteralInstruction;
import com.android.tools.smali.dexlib2.iface.instruction.OffsetInstruction;
import com.android.tools.smali.dexlib2.iface.instruction.ReferenceInstruction;
import com.android.tools.smali.dexlib2.iface.reference.*;
import com.android.tools.smali.dexlib2.iface.value.*;
import com.android.tools.smali.dexlib2.immutable.ImmutableClassDef;
import com.android.tools.smali.dexlib2.immutable.ImmutableDexFile;
import com.android.tools.smali.dexlib2.immutable.ImmutableMethod;
import com.android.tools.smali.dexlib2.immutable.reference.ImmutableMethodReference;

import java.io.File;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.*;

public final class UnityDexModule {
    private static final String APK_SHA = "cbb589db6c0cad6680c7c1b86d4d423ffa12218a625be480bbcced5d832f0924";
    private static final String UNITY = "Lcom/unity3d/player/";
    private static final String PLAYER = UNITY + "UnityPlayer;";
    private static final String HOST = "Lcom/tagundo/elichika/mv/NativeMvActivity;";
    private static final String MV_HOST = "Ldev/elichika/native_mv/UnityMvHost;";
    private static final String ACTIVITY = "Landroid/app/Activity;";
    private static final String WINDOW = "Landroid/view/Window;";
    private static final String VIEW = "Landroid/view/View;";
    private static final String RESOURCES = "Landroid/content/res/Resources;";
    private static final String TEXT = "Ljava/lang/String;";
    private static final String LABEL_LOOKUP = PLAYER + "->a(Landroid/content/Context;)" + TEXT;
    private static final String LABEL_FALLBACK = HOST + "->unityContentDescription(" + RESOURCES + "I)" + TEXT;
    private static final String FOCUS = "Lcom/klab/lovelive/allstars/fovmod/FovMod;";
    private static final String BILLING_RECEIVER = "Lcom/android/billingclient/api/zzg;";
    private static final String CONTEXT = "Landroid/content/Context;";
    private static final String RECEIVER = "Landroid/content/BroadcastReceiver;";
    private static final String FILTER = "Landroid/content/IntentFilter;";
    private static final String INTENT = "Landroid/content/Intent;";
    private static final String OFFLINE_BILLING = "Ldev/elichika/native_mv/OfflineBilling;";
    private static final Opcodes OPS = Opcodes.forApi(23);

    private static void require(boolean okay, String message) {
        if (!okay) throw new IllegalStateException(message);
    }

    private static void checkPin(Path file) throws Exception {
        var digest = MessageDigest.getInstance("SHA-256");
        try (var stream = Files.newInputStream(file)) {
            byte[] chunk = new byte[1024 * 1024];
            int count;
            while ((count = stream.read(chunk)) != -1) digest.update(chunk, 0, count);
        }
        require(APK_SHA.equals(HexFormat.of().formatHex(digest.digest())), "Exact local official GL APK required");
    }

    private static Map<String, ClassDef> read(String apk) throws Exception {
        var dex = DexFileFactory.loadDexEntry(new File(apk), "classes.dex", true, OPS).getDexFile();
        return sorted(dex.getClasses());
    }

    private static Map<String, ClassDef> readHost(String apk) throws Exception {
        var container = DexFileFactory.loadDexContainer(new File(apk), OPS);
        Map<String, ClassDef> result = new TreeMap<>();
        for (String name : container.getDexEntryNames()) {
            if (!name.matches("classes(?:[2-9]\\d*|1\\d+)?\\.dex")) continue;
            var dex = container.getEntry(name).getDexFile();
            for (ClassDef item : dex.getClasses()) {
                require(result.put(item.getType(), item) == null, "Duplicate host DEX class");
            }
        }
        require(result.containsKey("Lcom/tagundo/elichika/MainActivity;"), "Elichika host classes are missing");
        return result;
    }

    private static Map<String, ClassDef> sorted(Iterable<? extends ClassDef> classes) {
        Map<String, ClassDef> result = new TreeMap<>();
        for (ClassDef item : classes) require(result.put(item.getType(), item) == null, "Duplicate DEX class");
        return result;
    }

    private static String sig(MethodReference m) {
        StringBuilder value = new StringBuilder(m.getDefiningClass()).append("->").append(m.getName()).append('(');
        for (CharSequence parameter : m.getParameterTypes()) value.append(parameter);
        return value.append(')').append(m.getReturnType()).toString();
    }

    private static boolean call(Instruction instruction, String expected) {
        return instruction instanceof ReferenceInstruction ref
            && ref.getReference() instanceof MethodReference method && sig(method).equals(expected);
    }

    private static void collectType(Set<String> out, String descriptor) {
        if (descriptor == null) return;
        int start = 0;
        while (start < descriptor.length() && descriptor.charAt(start) == '[') start++;
        if (start < descriptor.length() && descriptor.charAt(start) == 'L') out.add(descriptor.substring(start));
    }

    private static void collectReference(Set<String> out, Reference ref) {
        if (ref instanceof TypeReference type) collectType(out, type.getType());
        if (ref instanceof FieldReference field) {
            collectType(out, field.getDefiningClass());
            collectType(out, field.getType());
        }
        if (ref instanceof MethodReference method) {
            collectType(out, method.getDefiningClass());
            collectType(out, method.getReturnType());
            method.getParameterTypes().forEach(parameter -> collectType(out, parameter.toString()));
        }
    }

    private static void collectValue(Set<String> out, EncodedValue value) {
        if (value instanceof TypeEncodedValue type) collectType(out, type.getValue());
        if (value instanceof FieldEncodedValue field) collectReference(out, field.getValue());
        if (value instanceof EnumEncodedValue field) collectReference(out, field.getValue());
        if (value instanceof MethodEncodedValue method) collectReference(out, method.getValue());
        if (value instanceof ArrayEncodedValue array) array.getValue().forEach(item -> collectValue(out, item));
        if (value instanceof AnnotationEncodedValue annotation) {
            collectType(out, annotation.getType());
            for (AnnotationElement element : annotation.getElements()) collectValue(out, element.getValue());
        }
        require(!(value instanceof MethodHandleEncodedValue || value instanceof MethodTypeEncodedValue),
                "Unexpected encoded method handle or prototype in the pinned legacy DEX");
    }

    private static void collectAnnotation(Set<String> out, Annotation annotation) {
        collectType(out, annotation.getType());
        for (AnnotationElement element : annotation.getElements()) collectValue(out, element.getValue());
    }

    private static Set<String> references(ClassDef owner, Set<String> observedStrings, Set<String> focusCalls) {
        Set<String> out = new TreeSet<>();
        collectType(out, owner.getSuperclass());
        owner.getInterfaces().forEach(item -> collectType(out, item));
        owner.getAnnotations().forEach(item -> collectAnnotation(out, item));
        for (var field : owner.getFields()) {
            collectReference(out, field);
            collectValue(out, field.getInitialValue());
            field.getAnnotations().forEach(item -> collectAnnotation(out, item));
        }
        for (Method method : owner.getMethods()) {
            collectReference(out, method);
            method.getAnnotations().forEach(item -> collectAnnotation(out, item));
            for (var parameter : method.getParameters()) {
                parameter.getAnnotations().forEach(item -> collectAnnotation(out, item));
            }
            var body = method.getImplementation();
            if (body == null) continue;
            for (var block : body.getTryBlocks()) {
                for (var handler : block.getExceptionHandlers()) collectType(out, handler.getExceptionType());
            }
            for (Instruction instruction : body.getInstructions()) {
                if (!(instruction instanceof ReferenceInstruction reference)) continue;
                Reference ref = reference.getReference();
                require(!(ref instanceof CallSiteReference || ref instanceof MethodHandleReference
                            || ref instanceof MethodProtoReference), "Unexpected advanced DEX reference");
                collectReference(out, ref);
                if (ref instanceof MethodReference methodRef && FOCUS.equals(methodRef.getDefiningClass())) {
                    focusCalls.add(sig(methodRef));
                }
                if (ref instanceof StringReference literal) {
                    String value = literal.getString();
                    if (value.startsWith("unity.") || value.startsWith("unityplayer.")
                            || value.startsWith("com.unity3d.") || value.startsWith("assets/bin/")
                            || value.contains("unity_splash") || value.equals("unity")) {
                        observedStrings.add(value);
                    }
                    if (value.matches("[A-Za-z_$][A-Za-z0-9_$]*(\\.[A-Za-z_$][A-Za-z0-9_$]*)+")) {
                        collectType(out, "L" + value.replace('.', '/') + ";");
                    }
                }
            }
        }
        return out;
    }

    private record RenderSite(ClassDef owner, Method method, List<? extends Instruction> instructions, int index) {}

    private static RenderSite site(Iterable<ClassDef> classes) {
        RenderSite match = null;
        for (ClassDef owner : classes) {
            for (Method method : owner.getMethods()) {
                if (method.getImplementation() == null) continue;
                List<Instruction> instructions = new ArrayList<>();
                method.getImplementation().getInstructions().forEach(instructions::add);
                for (int i = 0; i < instructions.size(); i++) {
                    if (!call(instructions.get(i), PLAYER + "->nativeRender()Z")) continue;
                    require(match == null, "More than one Unity nativeRender call site");
                    match = new RenderSite(owner, method, instructions, i);
                }
            }
        }
        require(match != null, "Unity nativeRender call site absent");
        return match;
    }

    private static ClassDef withMethod(RenderSite site, MutableMethodImplementation body) {
        var target = site.method();
        List<Method> methods = new ArrayList<>();
        for (Method method : site.owner().getMethods()) {
            if (sig(method).equals(sig(target))) {
                method = new ImmutableMethod(target.getDefiningClass(), target.getName(), target.getParameters(),
                        target.getReturnType(), target.getAccessFlags(), target.getAnnotations(),
                        target.getHiddenApiRestrictions(), body);
            }
            methods.add(method);
        }
        var owner = site.owner();
        return new ImmutableClassDef(owner.getType(), owner.getAccessFlags(), owner.getSuperclass(),
                owner.getInterfaces(), owner.getSourceFile(), owner.getAnnotations(), owner.getFields(), methods);
    }

    private static boolean stringLiteral(Instruction instruction, String expected) {
        return instruction instanceof ReferenceInstruction ref
                && ref.getReference() instanceof StringReference value && value.getString().equals(expected);
    }

    private static RenderSite labelLookup(ClassDef owner, boolean patched) {
        Method target = null;
        for (Method method : owner.getMethods()) {
            if (!sig(method).equals(LABEL_LOOKUP)) continue;
            require(target == null, "More than one Unity accessibility label helper");
            target = method;
        }
        require(target != null && target.getAccessFlags() == 0x000a && target.getImplementation() != null,
                "Unity accessibility label helper changed");
        var implementation = target.getImplementation();
        List<Instruction> instructions = new ArrayList<>();
        implementation.getInstructions().forEach(instructions::add);
        require(instructions.size() == 13 && implementation.getRegisterCount() == 5
                        && implementation.getTryBlocks().isEmpty()
                        && stringLiteral(instructions.get(4), "game_view_content_description")
                        && stringLiteral(instructions.get(5), "string")
                        && call(instructions.get(8), RESOURCES + "->getIdentifier(" + TEXT + TEXT + TEXT + ")I")
                        && instructions.get(9).getOpcode() == Opcode.MOVE_RESULT,
                "Unity accessibility resource name/type/lookup changed");
        Instruction lookup = instructions.get(10);
        require(lookup instanceof FiveRegisterInstruction registers && registers.getRegisterCount() == 2
                        && registers.getRegisterC() == 0 && registers.getRegisterD() == 4
                        && lookup.getOpcode() == (patched ? Opcode.INVOKE_STATIC : Opcode.INVOKE_VIRTUAL)
                        && call(lookup, patched ? LABEL_FALLBACK : RESOURCES + "->getString(I)" + TEXT)
                        && instructions.get(11).getOpcode() == Opcode.MOVE_RESULT_OBJECT
                        && instructions.get(12).getOpcode() == Opcode.RETURN_OBJECT,
                "Unity accessibility getString call, registers or return flow changed");
        return new RenderSite(owner, target, instructions, 10);
    }

    private static RenderSite billingRegistration(ClassDef owner, boolean patched) {
        require(owner != null && owner.getType().equals(BILLING_RECEIVER), "Pinned billing receiver is missing");
        Method target = null;
        String signature = BILLING_RECEIVER + "->zzb(" + CONTEXT + FILTER + ")V";
        for (Method method : owner.getMethods()) {
            if (!sig(method).equals(signature)) continue;
            require(target == null, "More than one billing receiver registration method");
            target = method;
        }
        require(target != null && target.getAccessFlags() == 0x0011 && target.getImplementation() != null,
                "Pinned billing receiver registration method changed");
        var implementation = target.getImplementation();
        List<Instruction> instructions = new ArrayList<>();
        implementation.getInstructions().forEach(instructions::add);
        require(implementation.getRegisterCount() == 4 && implementation.getTryBlocks().isEmpty()
                        && instructions.size() == 9
                        && instructions.get(0).getOpcode() == Opcode.IGET_BOOLEAN
                        && instructions.get(1).getOpcode() == Opcode.IF_NEZ
                        && instructions.get(2).getOpcode() == Opcode.IGET_OBJECT
                        && instructions.get(3).getOpcode() == Opcode.INVOKE_STATIC
                        && instructions.get(4).getOpcode() == Opcode.MOVE_RESULT_OBJECT
                        && instructions.get(6).getOpcode() == Opcode.CONST_4
                        && instructions.get(7).getOpcode() == Opcode.IPUT_BOOLEAN
                        && instructions.get(8).getOpcode() == Opcode.RETURN_VOID,
                "Original billing receiver control flow changed");
        Instruction registration = instructions.get(5);
        String expected = patched ? OFFLINE_BILLING + "->register(" + CONTEXT + RECEIVER + FILTER + ")" + INTENT
                : CONTEXT + "->registerReceiver(" + RECEIVER + FILTER + ")" + INTENT;
        require(registration instanceof FiveRegisterInstruction registers && registers.getRegisterCount() == 3
                        && registers.getRegisterC() == 2 && registers.getRegisterD() == 0
                        && registers.getRegisterE() == 3
                        && registration.getOpcode() == (patched ? Opcode.INVOKE_STATIC : Opcode.INVOKE_VIRTUAL)
                        && call(registration, expected),
                "Pinned billing receiver method, registers, or descriptor changed");
        return new RenderSite(owner, target, instructions, 5);
    }

    private static void write(Path file, Map<String, ClassDef> classes) throws Exception {
        DexFileFactory.writeDexFile(file.toString(), new ImmutableDexFile(OPS, classes.values()));
    }

    private static ClassDef windowRequests(ClassDef player, boolean patch) {
        player = replaceWindowRequest(player, patch, PLAYER + "->m()V", 0x0002, 3, 10, 8, 1024, 0, 1, 1,
                new ImmutableMethodReference(WINDOW, "setFlags", List.of("I", "I"), "V"),
                new ImmutableMethodReference(MV_HOST, "setUnityWindowFlags", List.of(WINDOW, "I", "I"), "V"));
        return replaceWindowRequest(player, patch, PLAYER + "->a(" + ACTIVITY + ")V", 0x000a, 4, 19, 17, 7, 3, 0, -1,
                new ImmutableMethodReference(VIEW, "setSystemUiVisibility", List.of("I"), "V"),
                new ImmutableMethodReference(MV_HOST, "setUnityDecorVisibility", List.of(VIEW, "I"), "V"));
    }

    private static ClassDef beforeNativeWindowStartup(ClassDef player, boolean patch) {
        final String ctor = PLAYER + "-><init>(" + CONTEXT + ")V";
        final var init = new ImmutableMethodReference(PLAYER, "initJni", List.of(CONTEXT), "V");
        final var prepare = new ImmutableMethodReference(MV_HOST, "prepareUnityWindowPolicy", List.of(CONTEXT), "V");
        Method owner = null;
        for (Method candidate : player.getMethods()) {
            if (!sig(candidate).equals(ctor)) continue;
            require(owner == null, "Duplicate Unity constructor");
            owner = candidate;
        }
        require(owner != null && owner.getAccessFlags() == 0x10001 && owner.getImplementation() != null,
                "Pinned Unity constructor differs");
        var implementation = owner.getImplementation();
        List<Instruction> instructions = new ArrayList<>();
        implementation.getInstructions().forEach(instructions::add);
        int nativeIndex = -1;
        for (int index = 0; index < instructions.size(); ++index) {
            if (!call(instructions.get(index), sig(init))) continue;
            require(nativeIndex == -1, "Duplicate original Unity initJni call");
            nativeIndex = index;
        }
        require(nativeIndex > 2 && nativeIndex + 1 < instructions.size() && implementation.getRegisterCount() == 8 &&
                        implementation.getTryBlocks().isEmpty() && instructions.get(nativeIndex).getOpcode() == Opcode.INVOKE_DIRECT &&
                        instructions.get(nativeIndex) instanceof FiveRegisterInstruction nativeRegisters &&
                        nativeRegisters.getRegisterCount() == 2 && nativeRegisters.getRegisterC() == 6 &&
                        nativeRegisters.getRegisterD() == 7 && instructions.get(nativeIndex + 1).getOpcode() == Opcode.IGET_OBJECT,
                "Pinned Unity initJni call or registers differ");
        int preparationIndex = patch ? nativeIndex : nativeIndex - 1;
        require(instructions.get(preparationIndex - 1).getOpcode() == Opcode.RETURN_VOID,
                "Original Unity constructor failed-load exit moved");
        if (!patch) {
            final var preparation = instructions.get(preparationIndex);
            require(preparation.getOpcode() == Opcode.INVOKE_STATIC && call(preparation, sig(prepare)) &&
                            preparation instanceof FiveRegisterInstruction prepRegisters &&
                            prepRegisters.getRegisterCount() == 1 && prepRegisters.getRegisterC() == 7,
                    "Unity window preparation callback is not on the initJni entry");
        }

        int address = 0;
        for (int i = 0; i < preparationIndex; ++i) address += instructions.get(i).getCodeUnits();
        int current = 0;
        boolean afterLoad = false, afterSuccess = false;
        for (int i = 0; i < preparationIndex; ++i) {
            final Instruction instruction = instructions.get(i);
            afterLoad |= call(instruction, PLAYER + "->a(Landroid/content/pm/ApplicationInfo;)V");
            if (afterLoad && i >= 2 && instruction.getOpcode() == Opcode.IF_NEZ &&
                    instruction instanceof OffsetInstruction branch && current + branch.getCodeOffset() == address &&
                    call(instructions.get(i - 2), UNITY + "n;->c()Z") &&
                    instructions.get(i - 1).getOpcode() == Opcode.MOVE_RESULT) afterSuccess = true;
            current += instruction.getCodeUnits();
        }
        require(afterSuccess, "Unity window preparation is not reached by the native loader success branch");
        var body = new MutableMethodImplementation(implementation);
        final var original = new BuilderInstruction35c(Opcode.INVOKE_DIRECT, 2, 6, 7, 0, 0, 0, init);
        if (patch) {
            // Keep the loader's success label on the guard, not on the moved
            // native call after it.
            body.replaceInstruction(nativeIndex, new BuilderInstruction35c(Opcode.INVOKE_STATIC, 1, 7, 0, 0, 0, 0, prepare));
            body.addInstruction(nativeIndex + 1, original);
        } else {
            body.removeInstruction(nativeIndex);
            body.replaceInstruction(preparationIndex, original);
        }
        return withMethod(new RenderSite(player, owner, instructions, preparationIndex), body);
    }

    private static ClassDef replaceWindowRequest(ClassDef owner, boolean patch, String method,
                                                 int flags, int registers, int length, int index, int value,
                                                 int receiver, int first, int second,
                                                 ImmutableMethodReference stock, ImmutableMethodReference guarded) {
        Method original = null;
        for (Method candidate : owner.getMethods()) {
            if (!sig(candidate).equals(method)) continue;
            require(original == null, "Duplicate Unity window request owner");
            original = candidate;
        }
        require(original != null && original.getAccessFlags() == flags && original.getImplementation() != null,
                "Pinned Unity window request owner differs");
        var implementation = original.getImplementation();
        List<Instruction> instructions = new ArrayList<>();
        implementation.getInstructions().forEach(instructions::add);
        require(instructions.size() == length && implementation.getRegisterCount() == registers
                        && implementation.getTryBlocks().isEmpty()
                        && instructions.get(index-1) instanceof NarrowLiteralInstruction literal
                        && literal.getNarrowLiteral() == value
                        && instructions.get(index+1).getOpcode() == Opcode.RETURN_VOID,
                "Pinned Unity window request control flow differs");
        final var current = instructions.get(index);
        final int arguments = second < 0 ? 2 : 3;
        require(current instanceof FiveRegisterInstruction invocation && invocation.getRegisterCount() == arguments
                        && invocation.getRegisterC() == receiver && invocation.getRegisterD() == first
                        && (second < 0 || invocation.getRegisterE() == second)
                        && current.getOpcode() == (patch ? Opcode.INVOKE_VIRTUAL : Opcode.INVOKE_STATIC)
                        && call(current, sig(patch ? stock : guarded)),
                "Pinned Unity window request target or registers differ");
        var body = new MutableMethodImplementation(implementation);
        body.replaceInstruction(index, new BuilderInstruction35c(patch ? Opcode.INVOKE_STATIC : Opcode.INVOKE_VIRTUAL,
                arguments, receiver, first, Math.max(second, 0), 0, 0, patch ? guarded : stock));
        return withMethod(new RenderSite(owner, original, instructions, index), body);
    }

    private static void patchAndVerify(Path output, Map<String, ClassDef> classes, RenderSite baseline) throws Exception {
        require(!Files.exists(output), "Fresh private DEX output expected");
        var instructions = baseline.instructions();
        require(sig(baseline.method()).equals(PLAYER + "->c(" + PLAYER + ")Z")
                        && baseline.index() == 0 && instructions.size() == 3
                        && baseline.method().getImplementation().getTryBlocks().isEmpty()
                        && instructions.get(0).getOpcode() == Opcode.INVOKE_DIRECT
                        && instructions.get(1).getOpcode() == Opcode.MOVE_RESULT
                        && instructions.get(2).getOpcode() == Opcode.RETURN,
                "Unexpected nativeRender accessor control flow");
        var callback = new ImmutableMethodReference(HOST, "onUnityTick", List.of(), "V");
        var body = new MutableMethodImplementation(baseline.method().getImplementation());
        body.addInstruction(0, new BuilderInstruction35c(Opcode.INVOKE_STATIC, 0, 0, 0, 0, 0, 0, callback));
        ClassDef tickPatched = withMethod(baseline, body);
        RenderSite oldLabel = labelLookup(tickPatched, false);
        var labelBody = new MutableMethodImplementation(oldLabel.method().getImplementation());
        var fallback = new ImmutableMethodReference(HOST, "unityContentDescription", List.of(RESOURCES, "I"), TEXT);
        labelBody.replaceInstruction(oldLabel.index(),
                new BuilderInstruction35c(Opcode.INVOKE_STATIC, 2, 0, 4, 0, 0, 0, fallback));
        RenderSite oldBilling = billingRegistration(classes.get(BILLING_RECEIVER), false);
        var billingBody = new MutableMethodImplementation(oldBilling.method().getImplementation());
        var billingRegister = new ImmutableMethodReference(OFFLINE_BILLING, "register",
                List.of(CONTEXT, RECEIVER, FILTER), INTENT);
        billingBody.replaceInstruction(oldBilling.index(),
                new BuilderInstruction35c(Opcode.INVOKE_STATIC, 3, 2, 0, 3, 0, 0, billingRegister));

        Path dir = Files.createTempDirectory(output.getParent(), ".unity-dex-verification-");
        Path unpatched = dir.resolve("stock.dex"), patched = dir.resolve("overlay.dex"), reverted = dir.resolve("reverted.dex");
        try {
            write(unpatched, classes);
            Map<String, ClassDef> edited = new TreeMap<>(classes);
            edited.put(PLAYER, beforeNativeWindowStartup(windowRequests(withMethod(oldLabel, labelBody), true), true));
            edited.put(BILLING_RECEIVER, withMethod(oldBilling, billingBody));
            write(patched, edited);
            var decoded = sorted(DexFileFactory.loadDexFile(patched.toFile(), OPS).getClasses());
            RenderSite emittedBilling = billingRegistration(decoded.get(BILLING_RECEIVER), true);
            var restoreBilling = new MutableMethodImplementation(emittedBilling.method().getImplementation());
            var originalBilling = new ImmutableMethodReference(CONTEXT, "registerReceiver",
                    List.of(RECEIVER, FILTER), INTENT);
            restoreBilling.replaceInstruction(emittedBilling.index(),
                    new BuilderInstruction35c(Opcode.INVOKE_VIRTUAL, 3, 2, 0, 3, 0, 0, originalBilling));
            decoded.put(BILLING_RECEIVER, withMethod(emittedBilling, restoreBilling));
            RenderSite emittedLabel = labelLookup(decoded.get(PLAYER), true);
            var restoreLabel = new MutableMethodImplementation(emittedLabel.method().getImplementation());
            var originalLookup = new ImmutableMethodReference(RESOURCES, "getString", List.of("I"), TEXT);
            restoreLabel.replaceInstruction(emittedLabel.index(),
                    new BuilderInstruction35c(Opcode.INVOKE_VIRTUAL, 2, 0, 4, 0, 0, 0, originalLookup));
            decoded.put(PLAYER, beforeNativeWindowStartup(windowRequests(withMethod(emittedLabel, restoreLabel), false), false));
            RenderSite emitted = site(decoded.values());
            require(sig(emitted.method()).equals(sig(baseline.method())) && emitted.index() == 1
                            && emitted.instructions().size() == 4
                            && call(emitted.instructions().get(0), HOST + "->onUnityTick()V")
                            && emitted.instructions().get(0).getOpcode() == Opcode.INVOKE_STATIC
                            && emitted.instructions().get(2).getOpcode() == Opcode.MOVE_RESULT,
                    "Inserted callback or nativeRender adjacency did not round-trip");
            var reverse = new MutableMethodImplementation(emitted.method().getImplementation());
            reverse.removeInstruction(0);
            decoded.put(emitted.owner().getType(), withMethod(emitted, reverse));
            write(reverted, decoded);
            require(Files.mismatch(unpatched, reverted) == -1,
                    "Restoring the expected edits did not recover all stock closure bytes");
            Files.move(patched, output);
        } finally {
            Files.deleteIfExists(reverted);
            Files.deleteIfExists(patched);
            Files.deleteIfExists(unpatched);
            Files.deleteIfExists(dir);
        }
        System.out.println("PRESERVATION PASS: tick, accessibility label, billing registration and scoped window calls; reverting restores all stock DEX bytes");
    }

    public static void main(String[] args) throws Exception {
        require(args.length == 2 || args.length == 3, "Usage: source-gl.apk host.apk [private-output.dex]");
        Path source = Path.of(args[0]);
        checkPin(source);
        Map<String, ClassDef> all = read(args[0]), host = readHost(args[1]);
        Set<String> observedStrings = new TreeSet<>(), missing = new TreeSet<>(), focusCalls = new TreeSet<>();
        Map<String, ClassDef> closure = new TreeMap<>();
        ArrayDeque<String> pending = new ArrayDeque<>();
        all.keySet().stream().filter(name -> name.startsWith(UNITY) && !name.equals(UNITY + "UnityPlayerActivity;")).forEach(pending::add);
        pending.add("Lbitter/jnibridge/JNIBridge;");
        pending.add("Lorg/fmod/FMODAudioDevice;");
        pending.add("Lcom/criware/filesystem/CriFsWebInstaller;");
        pending.add("Lcom/criware/filesystem/CriFsWebInstaller$Config;");
        pending.add("Lcom/klab/nativeinput/NativeInputJava;");
        pending.add("Lcom/klab/jackpot/UnityBridge;");
        pending.add("Lcom/klab/jackpot/UnityPermissionBridge;");
        pending.add("Lcom/klab/jackpot/billing/UnityBridge;");
        pending.add("Lcom/klab/jackpot/platformmessage/UnityBridge;");
        pending.add("Lcom/klab/jackpot/notification/UnityBridge;");
        pending.add("Lpenguin/klab/com/nativeutility/network/UnityBridge;");
        pending.add("Lcom/klab/jackpot/SignGenerator;");
        pending.add("Lcom/klab/jackpot/Listener;");
        pending.add("Lcom/klab/jackpot/PermissionListener;");
        Set<String> hostSharedReferences = new TreeSet<>();
        while (!pending.isEmpty()) {
            String name = pending.remove();
            if (closure.containsKey(name)) continue;
            ClassDef cls = all.get(name);
            require(cls != null, "Class closure omitted an input");
            require(!host.containsKey(name), "Host already has class " + name);
            require(!name.startsWith("Lcom/klab/lovelive/"), "Unity closure would add an original game Java class");
            require(!name.startsWith("Lcom/adjust/") && !name.startsWith("Lcom/google/android/gms/auth/")
                    && !name.startsWith("Lcom/google/android/gms/games/"),
                    "Unexpected analytics or Play auth library in the SDK closure");
            String ancestor = name;
            while (ancestor != null && all.containsKey(ancestor)) {
                ancestor = all.get(ancestor).getSuperclass();
                boolean component = ancestor != null && Set.of("Landroid/app/Activity;",
                        "Landroid/app/Application;", "Landroid/app/Service;",
                        "Landroid/content/BroadcastReceiver;", "Landroid/content/ContentProvider;").contains(ancestor);
                require(!component || Set.of("Lcom/android/billingclient/api/ProxyBillingActivity;",
                        "Lcom/android/billingclient/api/zzg;",
                        "Lcom/klab/jackpot/notification/LocalNotificationReceiver;").contains(name),
                        "Unexpected Android component class in the DEX closure: " + name);
            }

            closure.put(name, cls);
            for (String ref : references(cls, observedStrings, focusCalls)) {
                if (FOCUS.equals(ref)) continue;
                if (host.containsKey(ref)) {
                    if (all.containsKey(ref)) hostSharedReferences.add(ref);
                    continue;
                }

                if (all.containsKey(ref) && !closure.containsKey(ref)) pending.add(ref);
                else if (!all.containsKey(ref) && !host.containsKey(ref)
                            && !ref.startsWith("Ljava/") && !ref.startsWith("Ljavax/")
                            && !ref.startsWith("Landroid/") && !ref.startsWith("Lorg/json/")
                            && !ref.startsWith("Ldalvik/")) missing.add(ref);
            }
        }
        require(focusCalls.equals(Set.of(FOCUS + "->canResumeVisibleUnityWithoutFocus(Landroid/app/Activity;)Z")),
                "Unexpected Unity-to-FOV focus dependency " + focusCalls);
        RenderSite render = site(closure.values());
        System.out.println("Unity closure class count: " + closure.size());
        System.out.println("Non-Unity support classes: " + closure.keySet().stream().filter(x -> !x.startsWith(UNITY)).toList());
        System.out.println("Non-framework unresolved names: " + missing);
        System.out.println("Host-provided focus policy: " + focusCalls);
        System.out.println("Reused host-owned classes: " + hostSharedReferences);
        System.out.println("No manifest changes. Unregistered billing/notification SDK definitions; no Adjust or Play auth/game APIs");

        System.out.println("Original Unity strings: " + observedStrings);
        System.out.println("Render call: " + sig(render.method()) + " at " + render.index()
                + " opcodes " + render.instructions().stream().map(Instruction::getOpcode).toList());
        if (args.length == 3) patchAndVerify(Path.of(args[2]).toAbsolutePath(), closure, render);
    }
}
