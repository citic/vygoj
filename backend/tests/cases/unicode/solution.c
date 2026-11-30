#include <stdio.h>

int main(int argc, char* argv[]) {
  char line[256] = "";
  if (argc > 1 && fgets(line, sizeof line, stdin)) {
    printf("%s\n%s", argv[1], line);
  }
  return 0;
}
