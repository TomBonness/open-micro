# SPDX-FileCopyrightText: 2026 Open Micro Contributors
# SPDX-License-Identifier: Apache-2.0

if(CONFIG_OPEN_MICRO_SERVICE)
  zephyr_library()
  zephyr_library_include_directories(include)
  zephyr_library_sources(
    src/open_micro_service.c
    src/open_micro_transport.c
    src/open_micro_controls.c
    src/open_micro_behavior.c
    src/open_micro_power.c
  )
  zephyr_library_link_libraries(m)
endif()
