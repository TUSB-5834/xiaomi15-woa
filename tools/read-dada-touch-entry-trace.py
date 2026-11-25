"""Decode the fixed-size kernel entry records without executing device content."""
import argparse
import json
from pathlib import Path
import struct

STAGES = {1: 'native image entry', 3: 'FxDriverEntry return',
          10: 'DriverEntry', 11: 'WdfDriverCreate return',
          20: 'DeviceAdd', 21: 'FDO create', 22: 'wait lock create',
          23: 'default queue create', 24: 'report queue create', 25: 'diagnostic create return',
          30: 'prepare hardware', 31: 'resources mapped',
          41: 'diagnostic name', 42: 'diagnostic device create',
          43: 'diagnostic symbolic link', 44: 'diagnostic queue create',
          50: 'D0 entry', 91: 'native loader control entry', 92: 'native loader control unload'}
STAGES.update({301: 'WLAN hardware resources mapped', 302: 'WLAN PCIe setup result',
               303: 'WLAN PCIe SID configuration result', 304: 'WLAN kernel SMMU broker result',
               305: 'WLAN firmware read result', 306: 'WLAN MHI buffers prepared',
               307: 'WLAN MHI mission-mode startup', 308: 'WLAN IPCR channels started',
               310: 'WLAN WMI ready', 320: 'WLAN interface readiness wait',
               600: 'kernel SMMU broker request',
               700: 'WLAN class device initialization', 701: 'WLAN FDO creation',
               702: 'WLAN diagnostic endpoint creation', 703: 'WLAN WiFiCx initialization',
               704: 'WLAN interrupt creation', 705: 'WLAN DMA enabler creation'})
STAGES.update({800: 'WLAN D0 post-interrupt entry', 801: 'WLAN thread creation',
               802: 'WLAN thread reference', 803: 'before WLAN runtime ready wait',
               810: 'WLAN worker entry', 820: 'before MSI quiesce', 821: 'MSI quiesced',
               840: 'before PCI endpoint ID read', 841: 'PCI endpoint ID',
               842: 'before PCI command setup', 843: 'PCI command readback',
               844: 'PCIe capability offset', 845: 'MSI capability offset',
               846: 'before root MSI target read', 847: 'root MSI target',
               848: 'before endpoint SoC version read', 849: 'endpoint SoC version',
               890: 'PCIe/SMMU audit result', 891: 'audit stop before firmware and DMA'})
STAGES.update({910: 'CE ring initialization begins', 911: 'CE ring control readback',
               912: 'CE rings initialized', 920: 'HTC startup control header',
               921: 'WMI startup event', 922: 'WMI initialization request result',
               923: 'WMI READY accepted', 940: 'WMI READY first TLV header',
               941: 'WMI READY fixed TLV length', 942: 'WMI READY firmware status',
               943: 'WMI READY parse result', 944: 'WMI READY prerequisites',
               945: 'factory WLAN MAC registry read', 946: 'WMI READY MAC source'})
STAGES.update({70: 'before DMA buffer allocation', 71: 'DMA buffer allocation return',
               72: 'before clocks', 73: 'clocks ready', 74: 'before SMMU configuration',
               75: 'SMMU configuration return', 76: 'before GPI DMA start', 77: 'GPI DMA start return',
               78: 'before TouchComm initialization', 79: 'TouchComm initialization result',
               100: 'before SMMU register read', 101: 'SMMU register read value',
               110: 'before GPI register read', 111: 'GPI register read value',
               112: 'before GPI command', 113: 'GPI command return',
               114: 'before GENI GPI mode', 115: 'GENI GPI mode written',
               116: 'GPI instance selected', 117: 'SPI DMA transfer bytes', 118: 'SPI DMA transfer return'})
STAGES.update({102: 'before SMMU register write', 103: 'SMMU value to write', 104: 'SMMU write returned',
               120: 'restore owned SMMU route', 121: 'SMMU restore control result',
               122: 'GPI channels released; before SMMU restore', 123: 'SMMU restore return',
               124: 'before DMA buffer release', 125: 'release DMA buffer index', 126: 'DMA buffers released',
               127: 'before board restore', 128: 'board restore returned'})
PROTOCOL_FIELDS = {130: 'initializationStage', 131: 'lastCommand', 132: 'responseCode', 133: 'payloadLength',
                   134: 'messages', 135: 'firmwareBuild', 136: 'maxWrite', 137: 'configCapacity',
                   138: 'maxX', 139: 'maxY', 140: 'maxContacts', 141: 'appStatus'}
STAGES.update({k: 'TCM ' + v for k, v in PROTOCOL_FIELDS.items()})
STAGES.update({k: 'TCM part number word ' + str(k - 142) for k in range(142, 146)})
STAGES.update({150: 'before GPI IRQ routing restore', 151: 'GPI IRQ routing value to restore',
               152: 'GPI IRQ restore write returned', 153: 'before GPI IEOB pending clear',
               154: 'GPI IEOB pending clear returned'})
STAGES[198] = 'TCM report configuration bytes'
STAGES.update({240: 'TCM command request', 241: 'TCM command response',
               242: 'TCM command result', 243: 'TCM messages after command'})
STAGES.update({190: 'TCM last message header', 191: 'TCM last continuation header', 192: 'TCM message read complete',
               193: 'TCM message padding', 194: 'TCM payload bytes captured', 199: 'TCM configuration prefix captured'})
STAGES.update({k: 'TCM report configuration word ' + str(k - 200) for k in range(200, 232)})
for stage in range(51, 59):
    STAGES[stage] = 'D0 return at hardware stage ' + str(stage - 50)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('file', type=Path)
    args = parser.parse_args()
    data = args.file.read_bytes()
    records = []
    for offset in range(0, len(data) - len(data) % 24, 24):
        magic, stage, status, reserved, ticks = struct.unpack_from('<IIIIQ', data, offset)
        if magic != 0x33435444 or reserved:
            raise ValueError('Unexpected trace record at byte ' + str(offset))
        record = {'stage': stage, 'name': STAGES.get(stage, 'unknown'), 'interruptTime100ns': ticks}
        if stage in (940, 941, 942, 943, 944, 946):
            record['value'] = f'0x{status:08x}'
            if stage == 943:
                record['resultName'] = {0:'OK',1:'INVALID_INPUT',2:'TRUNCATED',3:'SHORT_FIXED',
                    4:'FIRMWARE_REJECTED',5:'INVALID_MAC',6:'MISSING_FIXED',7:'DUPLICATE_FIXED'}.get(status,'UNKNOWN')
            if stage == 946:
                record['macSource'] = {0: 'firmware', 1: 'Android persist'}.get(status, 'UNKNOWN')
        elif stage == 911:
            record.update(pipe=(status >> 16) & 255, statusRing=bool(status & 0x01000000),
                          registerValue=f'0x{status & 0xffff:04x}')
        elif stage == 920:
            record.update(header=f'0x{status:08x}', message=status & 0xffff, headerHigh16=status >> 16)
        elif stage == 921:
            record.update(eventId=status, eventName={1: 'SERVICE_READY', 2: 'READY',
                          0x4022: 'SERVICE_READY_EXT2'}.get(status, 'UNKNOWN'))
        elif stage in (100, 101, 102, 103, 110, 111, 150, 151):
            record['registerOffset' if stage in (100, 102, 110, 150) else 'registerValue'] = f'0x{status:08x}'
        elif stage == 79:
            result = status if status < 0x80000000 else status - 0x100000000
            record.update(result=result, resultName={0: 'OK', 1: 'EMPTY', -1: 'IO_ERROR', -2: 'PROTOCOL_ERROR',
                                                     -3: 'UNSUPPORTED', -4: 'TIMEOUT'}.get(result, 'UNKNOWN'), success=result == 0)
        elif stage in PROTOCOL_FIELDS:
            record[PROTOCOL_FIELDS[stage]] = status
        elif 142 <= stage <= 145:
            record.update(wordIndex=stage - 142, partNumberBytes=struct.pack('<I', status).hex())
        elif stage == 198:
            record['configurationBytes'] = status
        elif stage == 240:
            record.update(command=status & 255, firstPayloadByte=(status >> 8) & 255, requestLength=status >> 16)
        elif stage == 241:
            record.update(responseCode=status & 255, payloadLength=(status >> 8) & 0xffff, readComplete=bool(status >> 24))
        elif stage == 242:
            result = status if status < 0x80000000 else status - 0x100000000
            record.update(result=result, success=result == 0)
        elif stage == 243:
            record['messages'] = status
        elif 190 <= stage <= 194 or stage == 199:
            record['value'] = status
        elif 200 <= stage < 232:
            record.update(wordIndex=stage - 200, configurationData=struct.pack('<I', status).hex())
        elif stage == 120:
            record.update(route='QUP' if status >> 16 else 'GPI', slot=status & 0xffff)
        elif stage == 121:
            result = status if status < 0x80000000 else status - 0x100000000
            record.update(result=result, skipped=result == 1, success=result >= 0)
        elif stage == 125:
            record['bufferIndex'] = status
        elif stage == 112:
            record.update(event=bool(status & 0x80000000), instance=(status >> 16) & 7,
                          channel=(status >> 12) & 1, opcode=(status >> 4) & 255, targetState=status & 15)
        elif stage in (116, 117):
            record['instance' if stage == 116 else 'bytes'] = status
        else:
            record.update(status=f'0x{status:08x}', success=status < 0x80000000)
        records.append(record)
    print(json.dumps({'records': records, 'trailingIncompleteBytes': len(data) % 24}, indent=2))


if __name__ == '__main__':
    main()
