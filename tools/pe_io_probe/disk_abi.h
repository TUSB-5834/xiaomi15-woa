/* GPT fields from Microsoft's winioctl.h: PARTITION_INFORMATION_GPT,
   PARTITION_INFORMATION_EX, DRIVE_LAYOUT_INFORMATION_EX. ARM64/x64 ABI. */
typedef struct { U8 Type[16], Id[16]; U64 Attributes; U16 Name[36]; } DADA_GPT_INFO;
typedef struct {
  U32 Style; U16 Ordinal; U64 Start, Length; U32 Number;
  U8 Rewrite, Service; DADA_GPT_INFO Gpt;
} DADA_PARTITION_EX;
typedef struct { U8 Id[16]; U64 Start, Length; U32 Maximum; } DADA_GPT_LAYOUT;
typedef struct { U32 Style, Count; DADA_GPT_LAYOUT Gpt; DADA_PARTITION_EX Entries[1]; } DADA_LAYOUT_EX;
_Static_assert(sizeof(DADA_GPT_INFO)==112,"Windows GPT information ABI");
_Static_assert(sizeof(DADA_PARTITION_EX)==144,"Windows partition entry ABI");
_Static_assert(__builtin_offsetof(DADA_PARTITION_EX,Gpt)==32,"Windows GPT union offset");
_Static_assert(__builtin_offsetof(DADA_LAYOUT_EX,Entries)==48,"Windows layout entry offset");
#define ENTRY_BYTES ((U32)sizeof(DADA_PARTITION_EX))
#define ENTRY_OFFSET ((U32)__builtin_offsetof(DADA_LAYOUT_EX,Entries))
