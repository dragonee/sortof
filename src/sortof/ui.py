from collections import namedtuple


def input_until_valid(
    prompt,
    message,
    check=lambda x: x != '',
    default=None,
    default_prompt="{prompt} [{default}]: "
):
    if default:
        prompt = default_prompt.format(
            prompt=prompt.strip(': '),
            default=default,
        )

    while True:
        s = input(prompt)

        if s == '' and default:
            s = default

        if check(s):
            return s

        print(message)


Choice = namedtuple('Choice', ['name', 'description'], defaults=[''])

def ask_for_choices(choices, case_sensitive=True, read="", default=None):
    prompt = "[{},?] ".format(
        ",".join([choice.name.capitalize() for choice in choices])
    )

    def print_description():
        description = "{}".format(
            "\n".join([
                " ?- {}{}".format(
                    choice.name.capitalize(),
                    f": {choice.description}" if choice.description else ""
                )
                for choice in choices
            ])
        )

        print(description)

    if case_sensitive:
        match = lambda x, y: x == y
    else:
        match = lambda x, y: x.lower() == y.lower()

    if read:
        for choice in choices:
            if match(read[0], choice.name[0]):
                return (choice.name, read[1:])

    while True:
        s = input(prompt)

        if s == '?':
            print_description()
            continue

        if s == '' and default:
            return (default, '')

        if s == '':
            continue

        for choice in choices:
            if match(s[0], choice.name[0]):
                return (choice.name, s[1:])
