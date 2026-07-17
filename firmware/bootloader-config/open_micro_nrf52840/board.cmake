# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: Apache-2.0

set(MCU_VARIANT nrf52840)
set(CMAKE_C_FLAGS_MINSIZEREL "-Os -DNDEBUG" CACHE STRING
    "Open Micro bootloader size optimization" FORCE)
set(CMAKE_ASM_FLAGS_MINSIZEREL "-Os -DNDEBUG" CACHE STRING
    "Open Micro bootloader assembler optimization" FORCE)
