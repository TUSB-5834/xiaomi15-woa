// Offline inventory and selected decompilation of a caller-selected UEFI PE.
// @category Dada
import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

public class ExportUsbPower extends GhidraScript {
    public void run() throws Exception {
        String[] args = getScriptArgs();
        if (args.length < 1) throw new IllegalArgumentException("Output directory required");
        Path out = Paths.get(args[0]); Files.createDirectories(out);
        StringBuilder inv = new StringBuilder();
        inv.append("program=").append(currentProgram.getName()).append("\nlanguage=")
           .append(currentProgram.getLanguageID()).append("\nimage_base=")
           .append(currentProgram.getImageBase()).append("\n");
        FunctionIterator functions = currentProgram.getFunctionManager().getFunctions(true);
        while (functions.hasNext()) {
            Function f = functions.next();
            inv.append("function\t").append(f.getEntryPoint()).append("\t")
               .append(f.getName()).append("\t").append(f.getBody().getNumAddresses()).append("\n");
        }
        DataIterator data = currentProgram.getListing().getDefinedData(true);
        while (data.hasNext()) {
            Data d = data.next(); Object v = d.getValue();
            if (!(v instanceof String)) continue;
            inv.append("string\t").append(d.getAddress()).append("\t")
               .append(((String)v).replace("\n", "\\n").replace("\r", "\\r")).append("\n");
            ReferenceIterator refs = currentProgram.getReferenceManager().getReferencesTo(d.getAddress());
            while (refs.hasNext()) {
                Reference r = refs.next();
                Function f = currentProgram.getFunctionManager().getFunctionContaining(r.getFromAddress());
                inv.append("xref\t").append(r.getFromAddress()).append("\t")
                   .append(f == null ? "unknown" : f.getEntryPoint()).append("\n");
            }
        }
        Files.write(out.resolve("inventory.tsv"), inv.toString().getBytes(StandardCharsets.UTF_8));
        if (args.length > 1) {
            DecompInterface dc = new DecompInterface(); dc.openProgram(currentProgram);
            try {
                for (int i = 1; i < args.length; i++) {
                  for (String addr : args[i].split(",")) {
                    if (addr.startsWith("@")) {
                        StringBuilder refsText = new StringBuilder();
                        ReferenceIterator refs = currentProgram.getReferenceManager().getReferencesTo(toAddr(addr.substring(1)));
                        while (refs.hasNext()) {
                            Reference r = refs.next();
                            Function owner = currentProgram.getFunctionManager().getFunctionContaining(r.getFromAddress());
                            refsText.append(r.getFromAddress()).append("\t")
                                .append(owner == null ? "unknown" : owner.getEntryPoint()).append("\n");
                        }
                        Files.write(out.resolve("references-" + toAddr(addr.substring(1)) + ".tsv"),
                            refsText.toString().getBytes(StandardCharsets.UTF_8));
                        continue;
                    }
                    Function f = currentProgram.getFunctionManager().getFunctionAt(toAddr(addr));
                    if (f == null) {
                        disassemble(toAddr(addr));
                        f = createFunction(toAddr(addr), null);
                    }
                    if (f == null) throw new IllegalArgumentException("No function at " + addr);
                    DecompileResults result = dc.decompileFunction(f, 60, monitor);
                    if (!result.decompileCompleted()) throw new IllegalStateException(result.getErrorMessage());
                    Files.write(out.resolve("function-" + f.getEntryPoint() + ".c"),
                        result.getDecompiledFunction().getC().getBytes(StandardCharsets.UTF_8));
                    StringBuilder asm = new StringBuilder();
                    InstructionIterator instructions = currentProgram.getListing().getInstructions(f.getBody(), true);
                    while (instructions.hasNext()) {
                        Instruction ins = instructions.next();
                        asm.append(ins.getAddress()).append("\t").append(ins).append("\n");
                    }
                    Files.write(out.resolve("function-" + f.getEntryPoint() + ".asm"),
                        asm.toString().getBytes(StandardCharsets.UTF_8));
                  }
                }
            } finally { dc.dispose(); }
        }
    }
}
