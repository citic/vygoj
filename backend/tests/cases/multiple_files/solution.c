#include <stdio.h>

#include "adder.h"

int main(void) {
  long first = 0, second = 0;
  if (scanf("%ld %ld", &first, &second) == 2) {
    printf("%ld\n", add(first, second));
  }
  return 0;
}
